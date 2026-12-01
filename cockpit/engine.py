"""
engine.py - design -> MULTI-IFE input deck -> run -> score.

One "design" is a plain dict (JSON-serialisable):

    {
      "wavelength_nm": 351,                 # 351 | 527 | 1053
      "r_dt_um": 600.0,                     # radius of the solid DT sphere
      "layers": [                           # ablator layers, inside -> outside
          {"material": "Be", "thick_um": 40.0},
      ],
      "pulse": {"t_ns": [...], "p_tw": [...]},   # explicit table, OR
      "pulse_params": {...}                      # parametric pulse (see pulse.py)
    }

Everything that the hackathon brief marks as *Fixed* is hard-wired here and
verified again by `check_design`, so no agent / optimiser can leave the
allowed parameter space.
"""
from __future__ import annotations

import hashlib
import re
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MULTI_DIR = ROOT / "multi"
MULTI_EXE = Path(os.environ.get("MULTI_EXE", MULTI_DIR / "multi_ife_O2"))
TABLES = MULTI_DIR / "tables"

# ----------------------------------------------------------------------------
# Rules of the challenge (Hackathon_furtherdetails.pdf)
# ----------------------------------------------------------------------------
ENERGY_MJ = {351: 1.0, 527: 1.5, 1053: 2.0}
P_MAX_TW = 330.0
T_WINDOW_NS = 15.0
MIN_DT_NS = 0.1
T_EXIT_NS = 100.0
N_RAYS = 100
BEXP = 8.0
FWHM_FACTOR = 1.78
RMAX_FACTOR = 3.55
FLF = 0.06
ZMIN = 0.1
SCORE_NFUEL = 400
SCORE_ABL_DX_UM = 0.15
FORBIDDEN = {"CH", "HDC", "Polystyrene", "DLC", "Carbon"}

# ----------------------------------------------------------------------------
# Material library: only tables shipped with MULTI-IFE (no own tables needed)
# ----------------------------------------------------------------------------
DT_RHO = 0.25  # g/cm3 cryogenic DT ice

MATERIALS = {
    "DT": dict(
        zi=1.0, ai=2.5, rho=DT_RHO,
        eeos_id=52711, eeos_file="tables/DT",
        ieos_id=52712, ieos_file="tables/DT",
        z_id=-1,
        planck_id=20143000, planck_file="tables/DT20keV.PLANCK",
        ross_id=20144000, ross_file="tables/DT20keV.ROSS",
        eps_id=-1,
    ),
    "Be": dict(
        zi=4.0, ai=9.012, rho=1.85,
        eeos_id=304, eeos_file="tables/BE_eos_e",
        ieos_id=305, ieos_file="tables/BE_eos_i",
        z_id=-1,
        planck_id=20143000, planck_file="tables/Be20keV.PLANCK",
        ross_id=20144000, ross_file="tables/Be20keV.ROSS",
        eps_id=-1,
    ),
    "Al": dict(
        zi=13.0, ai=26.98, rho=2.70,
        eeos_id=10000304, eeos_file="tables/Al",
        ieos_id=10000305, ieos_file="tables/Al",
        z_id=10002000, z_file="tables/Al",
        planck_id=10003000, planck_file="tables/Al",
        ross_id=10004000, ross_file="tables/Al",
        eps_id=-1,
    ),
    # gold: table of the original MULTI distribution (CPC 1988), file tables/CPC88
    "Au": dict(
        zi=79.0, ai=196.967, rho=19.3,
        eeos_id=27000304, eeos_file="tables/CPC88",
        ieos_id=27000305, ieos_file="tables/CPC88",
        z_id=-1,
        planck_id=2701, planck_file="tables/CPC88",
        ross_id=2702, ross_file="tables/CPC88",
        eps_id=2703, eps_file="tables/CPC88",
    ),
}


# ----------------------------------------------------------------------------
# Pulse helpers
# ----------------------------------------------------------------------------
def pulse_energy_mj(t_ns, p_tw) -> float:
    """Energy of a piecewise-linear table: TW*ns = kJ."""
    t = np.asarray(t_ns, float)
    p = np.asarray(p_tw, float)
    return float(np.trapezoid(p, t)) / 1000.0


def resolve_pulse(design: dict) -> tuple[list[float], list[float]]:
    if "pulse" in design and design["pulse"]:
        return list(design["pulse"]["t_ns"]), list(design["pulse"]["p_tw"])
    from pulse import build_pulse  # local import (optimiser side)
    return build_pulse(design["pulse_params"], ENERGY_MJ[int(design["wavelength_nm"])])


# ----------------------------------------------------------------------------
# Rule checker ("stay inside the parameter list")
# ----------------------------------------------------------------------------
def check_design(design: dict) -> list[str]:
    """Return a list of rule violations (empty list == valid)."""
    v = []
    wl = int(design.get("wavelength_nm", 0))
    if wl not in ENERGY_MJ:
        v.append(f"wavelength {wl} nm not allowed (351/527/1053)")
        return v
    t, p = resolve_pulse(design)
    if len(t) != len(p) or len(t) < 3:
        v.append("pulse table malformed")
        return v
    if len(t) > 100:
        v.append(f"pulse table has {len(t)} points (MULTI limit 100)")
    if abs(p[0]) > 1e-12 or abs(p[-1]) > 1e-12:
        v.append("pulse table must start and end with P = 0")
    if t[0] < -1e-12 or t[-1] > T_WINDOW_NS + 1e-9:
        v.append(f"pulse outside window 0-{T_WINDOW_NS} ns")
    dts = np.diff(t)
    if np.any(dts < MIN_DT_NS - 1e-9):
        v.append(f"pulse point spacing < {MIN_DT_NS} ns")
    if max(p) > P_MAX_TW + 1e-9:
        v.append(f"peak power {max(p):.1f} TW > {P_MAX_TW} TW")
    if min(p) < 0:
        v.append("negative power")
    e = pulse_energy_mj(t, p)
    if e > ENERGY_MJ[wl] * (1 + 1e-6):
        v.append(f"laser energy {e:.4f} MJ > budget {ENERGY_MJ[wl]} MJ")
    if not (design.get("r_dt_um", 0) > 0):
        v.append("DT radius must be > 0")
    for lay in design.get("layers", []):
        m = lay["material"]
        if m in FORBIDDEN:
            v.append(f"ablator material {m} forbidden (no CH / HDC)")
        elif m not in MATERIALS or m == "DT":
            v.append(f"ablator material {m} has no table in library")
        if lay["thick_um"] <= 0:
            v.append("layer thickness must be > 0")
    return v


# ----------------------------------------------------------------------------
# Input deck writer
# ----------------------------------------------------------------------------
def _fmt(x: float) -> str:
    return f"{x:.8g}"


def write_input(design: dict, zoning: str = "fast", texit_ns: float | None = None,
                ns_bout: int = 8, dt_bout_ns: float = 0.25, comment: str = "") -> str:
    """Build the MULTI-IFE fort.12 text.

    zoning = "score" : organisers' scoring zoning (400 uniform DT cells,
                        ablator cells <= 0.15 um)
             "fast"  : coarse zoning for exploration
             "mid"   : intermediate
    """
    wl = int(design["wavelength_nm"])
    r_dt = design["r_dt_um"] * 1e-4  # cm
    layers = design.get("layers", [])
    r0 = r_dt + sum(l["thick_um"] for l in layers) * 1e-4
    t, p = resolve_pulse(design)
    texit = T_EXIT_NS if texit_ns is None else texit_ns

    if zoning.startswith("n"):          # custom: "n<nfuel>_d<abl dx um>"
        nfuel = int(zoning[1:].split("_d")[0])
        abl_dx, abl_max = float(zoning.split("_d")[1]), 10 ** 9
    elif zoning == "score":
        nfuel = SCORE_NFUEL
        abl_dx, abl_max = SCORE_ABL_DX_UM, 10 ** 9
    elif zoning == "mid":
        nfuel = 200
        abl_dx, abl_max = 0.4, 200
    else:
        nfuel = 100
        abl_dx, abl_max = 1.0, 80

    used = ["DT"] + [l["material"] for l in layers]
    mats = []
    # Radiation groups: every loaded opacity table must cover the merged group
    # structure.  Be tables share the 30-group/20 keV grid of DT20keV; the Al
    # table shares the 20-group grid of the DT table shipped in tables/DT.
    group_set = "20G" if ("Al" in used or "Au" in used) else "30G"
    if os.environ.get("MULTI_FORCE_GROUPS"):
        group_set = os.environ["MULTI_FORCE_GROUPS"]
    elif group_set == "20G" and "Be" in used:
        raise ValueError("Al/Au (20-group) and Be (30-group) opacity tables cannot be mixed in one run")
    for m in dict.fromkeys(used):
        d = dict(MATERIALS[m])
        if m == "DT" and group_set == "20G":
            d.update(planck_id=10003000, planck_file="tables/DT", ross_id=10004000, ross_file="tables/DT")
        lines = [f"&material", f"   name        = '{m}',",
                 f"   zi          = {d['zi']},", f"   ai          = {d['ai']},",
                 f"   eeos_id     = {d['eeos_id']},", f"   eeos_file   = '{d['eeos_file']}',",
                 f"   ieos_id     = {d['ieos_id']},", f"   ieos_file   = '{d['ieos_file']}',",
                 f"   z_id        = {d['z_id']},"]
        if d["z_id"] != -1:
            lines.append(f"   z_file      = '{d['z_file']}',")
        lines += [f"   planck_id   = {d['planck_id']},", f"   planck_file = '{d['planck_file']}',",
                  f"   ross_id     = {d['ross_id']},", f"   ross_file   = '{d['ross_file']}',",
                  f"   eps_id      = {d['eps_id']},"]
        if d["eps_id"] != -1:
            lines.append(f"   eps_file    = '{d['eps_file']}',")
        lines.append("/")
        mats.append("\n".join(lines))

    lay_txt = [
        "&layer",
        f"   nc          = {nfuel},",
        f"   thick       = {_fmt(r_dt)},              ! solid DT sphere radius (cm)",
        f"   r0          = {MATERIALS['DT']['rho']},",
        "   te0         = 0.00001,",
        "   ti0         = 0.00001,",
        "   zonpar      = 1.0,                 ! uniform",
        "   material    = 'DT',",
        "/",
    ]
    for l in layers:
        nc = min(abl_max, max(4, int(math.ceil(l["thick_um"] / abl_dx - 1e-9))))
        d = MATERIALS[l["material"]]
        lay_txt += [
            "&layer",
            f"   nc          = {nc},",
            f"   thick       = {_fmt(l['thick_um'] * 1e-4)},",
            f"   r0          = {l.get('rho', d['rho'])},",
            "   te0         = 0.00001,",
            "   ti0         = 0.00001,",
            "   zonpar      = 1.0,",
            f"   material    = '{l['material']}',",
            "/",
        ]

    def table(vals):
        out, row = [], []
        for x in vals:
            row.append(_fmt(x))
            if len(row) == 5:
                out.append(", ".join(row) + ",")
                row = []
        if row:
            out.append(", ".join(row) + ",")
        return ("\n" + " " * 17).join(out)

    hdr = [
        "!-----------------------------------------------------------------------------+",
        f"!  Marvel Fusion hackathon - direct-drive compression of a solid DT sphere",
        f"!  wavelength {wl} nm, energy budget {ENERGY_MJ[wl]} MJ, zoning: {zoning}",
        f"!  R_DT = {design['r_dt_um']:.3f} um, layers: "
        + (", ".join(f"{l['material']} {l['thick_um']:.3f} um" for l in layers) or "none"),
        f"!  table energy = {pulse_energy_mj(t, p):.5f} MJ, peak = {max(p):.2f} TW",
    ]
    if comment:
        hdr += [f"!  {c}" for c in comment.splitlines()]
    hdr.append("!-----------------------------------------------------------------------------+")

    params = f"""&parameters
!--problem definition (general)
   igeo        = 3,               ! spherical
   xmin        = 0.,
   texit       = {_fmt(texit * 1e-9)},
   nfuel       = {nfuel},
!--boundary conditions
   iright      = 0,               ! free outer boundary
   ileft       = 1,               ! symmetric centre
   alphal      = 0.,
   alphar      = 0.,
   betal       = 0.,
   betar       = 0.,              ! no radiation bath
   itype       = 2,
   tau         = 0.,
   trad        = 0.,
!--modeling options
   iradia      = 1,               ! multigroup radiation diffusion
   ihydro      = 1,
   iheation    = 1,
   model       = 0,               ! classical collisions (Spitzer-Haerm)
   fheat       = 8.0,
   fei         = 2.0,
   flaser      = 26.0,
   zmin        = {ZMIN},
   flf         = {FLF},
   inegpre     = 1,
!--numerical options
   nsplit      = 5,
   dtmin       = 1e-18,
   dtmax       = 100e-12,
   dtinit      = 1e-12,
   dtrvar      = 0.1,
   dttevar     = 1.e12,
   dttivar     = 1.e12,
   dtbreak     = 2.,
   dtfactor    = 2.,
   nexit       = 2000000,
   iwctrl      = 0,               ! equal energy partition (robust)
!--output control
   dt_aout     = 1000000.,
   ns_aout     = 100000000,
   dt_bout     = {_fmt(dt_bout_ns * 1e-9)},
   ns_bout     = {ns_bout},
   irad_left   = 1,
   irad_right  = 100000,
   nreduce     = 1,
/"""

    laser = f"""&pulse_3d
   pimax       = 1e19,            ! unit of power: 1 TW (erg/s)
   pitime      = 1e-9,            ! unit of time: 1 ns
   wl          = {_fmt(wl * 1e-7)},        ! wavelength (cm)
   itype       = 4,               ! tabulated shape
   nr          = {N_RAYS},
   rmax        = {_fmt(RMAX_FACTOR * r0)},       ! 3.55 * R0
   fwhm        = {_fmt(FWHM_FACTOR * r0)},       ! 1.78 * R0
   bexp        = {BEXP},
/
&pulse_shape
   ntab        = {len(t)},
   mtab        = 1,
   expo        = 1,
   ttab        = {table(t)}
   ptab        = {table(p)}
/"""
    return "\n".join(hdr + [params] + lay_txt + mats + [laser]) + "\n"


# ----------------------------------------------------------------------------
# fort.10 reader
# ----------------------------------------------------------------------------
_BADEXP = re.compile(r"(\d)([-+]\d{3})(?=\n|$)")


def read_fort10(path: Path) -> dict:
    """Parse MULTI's formatted 'binary' output into arrays."""
    with open(path, "r") as f:
        txt = f.read()
    # Fortran drops the 'E' for 3-digit exponents (0.15093-127) -> repair
    txt = _BADEXP.sub(r"\1E\2", txt)
    lines = txt.split("\n")
    pos = 0
    n1 = int(lines[pos]); pos += 1
    names1 = [s.strip() for s in lines[pos:pos + n1]]; pos += n1
    pos += n1  # indices
    vals1 = np.array(lines[pos:pos + n1], dtype=float); pos += n1
    n2 = int(lines[pos]); pos += 1
    names2 = [s.strip() for s in lines[pos:pos + n2]]; pos += n2
    pos += n2
    rest = lines[pos:]
    while rest and rest[-1].strip() == "":
        rest.pop()
    nrec = len(rest) // n2
    data = np.array(rest[:nrec * n2], dtype=float).reshape(nrec, n2)

    def cols(names, key):
        return [i for i, s in enumerate(names) if s == key]

    out = {"static": {}, "dyn": {}}
    for key in dict.fromkeys(names1):
        out["static"][key] = vals1[cols(names1, key)]
    for key in dict.fromkeys(names2):
        c = cols(names2, key)
        out["dyn"][key] = data[:, c[0]] if len(c) == 1 else data[:, c[0]:c[-1] + 1]
    return out


# ----------------------------------------------------------------------------
# Objective of the challenge
# ----------------------------------------------------------------------------
def score_output(out: dict, nfuel: int) -> dict:
    """rho_bar*R = 3 M(R) / (4 pi R^2), R <= DT radius, M(R) >= 50 % of DT mass.
    Maximum over R and time."""
    cmi = out["static"]["CMI"]            # mass coordinate at interfaces (g)
    x = out["dyn"]["X"]                   # (nrec, n+1) cm
    time_s = out["dyn"]["TIME"]
    m_dt = cmi[nfuel]
    j0 = int(np.searchsorted(cmi[:nfuel + 1], 0.5 * m_dt - 1e-30))
    j0 = max(j0, 1)
    js = np.arange(j0, nfuel + 1)
    xr = np.maximum(x[:, js], 1e-30)
    rr = 3.0 * cmi[js][None, :] / (4.0 * np.pi * xr ** 2)   # g/cm2
    best_j = np.argmax(rr, axis=1)
    best = rr[np.arange(len(time_s)), best_j]
    k = int(np.argmax(best))
    j = int(js[best_j[k]])
    r_dt_min = x[:, nfuel]
    laser_e = out["dyn"]["LASER"]         # erg (cumulative incident)
    dyn = out["dyn"]
    res = {
        "rhoR": float(best[k]),
        "t_peak_ns": float(time_s[k] * 1e9),
        "R_peak_um": float(x[k, j] * 1e4),
        "mass_frac_peak": float(cmi[j] / m_dt),
        "rho_mean_peak": float(3 * cmi[j] / (4 * np.pi * x[k, j] ** 3)),
        "rho_max": float(dyn["R"][:, :nfuel].max()),
        "m_dt_mg": float(m_dt * 1e3),
        "rhoR_full": float((3 * m_dt / (4 * np.pi * np.maximum(r_dt_min, 1e-30) ** 2)).max()),
        "rhoR_line_max": float(dyn["RHORDT"].max()),
        "laser_mj": float(laser_e[-1] * 1e-13),
        "absorbed_mj": float(dyn["DELAS"][-1] * 1e-13),
        "fusion_mj": float(dyn["FUSION"][-1] * 1e-13),
        "vimplo_max_km_s": float(dyn["VIMPLO"].max() * 1e-5),
        "alpha_at_peak": float(dyn["ALPHA"][k]),
        "ti_max_kev": float(dyn["TI"][:, :nfuel].max() * 1e-3),
        "t_end_ns": float(time_s[-1] * 1e9),
        "n_records": int(len(time_s)),
        "r_conv": float(x[0, nfuel] / max(x[k, nfuel], 1e-30)),
    }
    # reported peak power from energy increments
    dt = np.diff(time_s)
    de = np.diff(laser_e)
    ok = dt > 0
    res["p_peak_tw_reported"] = float((de[ok] / dt[ok]).max() * 1e-19) if ok.any() else 0.0
    res["series"] = {
        "t_ns": (time_s * 1e9).tolist(),
        "rhoR": best.tolist(),
    }
    return res


# ----------------------------------------------------------------------------
# Runner
# ----------------------------------------------------------------------------
def nfuel_of(zoning: str) -> int:
    if zoning.startswith("n"):
        return int(zoning[1:].split("_d")[0])
    return {"score": SCORE_NFUEL, "mid": 200}.get(zoning, 100)


def design_hash(design: dict, zoning: str) -> str:
    s = json.dumps({"d": design, "z": zoning}, sort_keys=True)
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def run_design(design: dict, zoning: str = "fast", texit_ns: float | None = None,
               keep_dir: str | os.PathLike | None = None, timeout_s: float = 3600,
               ns_bout: int = 8, dt_bout_ns: float = 0.25, want_profiles: bool = False) -> dict:
    """Run MULTI-IFE for one design and return the score dict."""
    viol = check_design(design)
    if viol:
        return {"ok": False, "error": "rule violation", "violations": viol, "rhoR": 0.0}
    deck = write_input(design, zoning=zoning, texit_ns=texit_ns, ns_bout=ns_bout, dt_bout_ns=dt_bout_ns)
    if keep_dir:
        wd = Path(keep_dir)
        wd.mkdir(parents=True, exist_ok=True)
    else:
        wd = Path(tempfile.mkdtemp(prefix="multi_"))
    try:
        for stale in ("fort.10", "fort.11", "block"):
            (wd / stale).unlink(missing_ok=True)
        (wd / "fort.12").write_text(deck)
        if not (wd / "tables").exists():
            os.symlink(TABLES, wd / "tables")
        t0 = time.time()
        with open(wd / "stdout.txt", "w") as so:
            try:
                proc = subprocess.run([str(MULTI_EXE)], cwd=wd, stdout=so, stderr=subprocess.STDOUT,
                                      timeout=timeout_s)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                rc = -9
        wall = time.time() - t0
        try:
            out = read_fort10(wd / "fort.10")
        except Exception as ex:  # noqa
            tail = (wd / "stdout.txt").read_text()[-600:]
            return {"ok": False, "error": f"no output ({ex})", "stdout_tail": tail, "rhoR": 0.0, "wall_s": wall}
        nfuel = nfuel_of(zoning)
        res = score_output(out, nfuel)
        res.update(ok=True, rc=rc, wall_s=wall, zoning=zoning)
        if want_profiles:
            res["profiles"] = extract_profiles(out, nfuel)
        return res
    finally:
        if not keep_dir:
            shutil.rmtree(wd, ignore_errors=True)


def extract_profiles(out: dict, nfuel: int, n_times: int = 240, n_cells: int = 160) -> dict:
    """Down-sampled r-t data for the cockpit plots."""
    dyn = out["dyn"]
    t = dyn["TIME"] * 1e9
    nrec = len(t)
    cmi = out["static"]["CMI"]
    m_dt = cmi[nfuel]
    # time sampling: uniform in record index (records are dense near stagnation)
    ti = np.unique(np.linspace(0, nrec - 1, min(n_times, nrec)).astype(int))
    n = dyn["R"].shape[1]
    ci = np.unique(np.linspace(0, n - 1, min(n_cells, n)).astype(int))
    x = dyn["X"]
    # Lagrangian trajectories of a few interfaces
    traj_idx = np.unique(np.linspace(0, n, 40).astype(int))
    js = np.arange(max(1, int(np.searchsorted(cmi[:nfuel + 1], 0.5 * m_dt))), nfuel + 1)
    rr = (3.0 * cmi[js][None, :] / (4.0 * np.pi * np.maximum(x[:, js], 1e-30) ** 2)).max(axis=1)
    dt = np.gradient(dyn["TIME"])
    power = np.gradient(dyn["LASER"]) / np.maximum(dt, 1e-30) * 1e-19
    k = int(np.argmax(rr))
    return {
        "t_ns": t[ti].tolist(),
        "rhoR": rr[ti].tolist(),
        "r_dt_um": (x[ti, nfuel] * 1e4).tolist(),
        "r_out_um": (x[ti, n] * 1e4).tolist(),
        "power_tw": power[ti].tolist(),
        "absorbed_frac": (1.0 - dyn["REF"][ti]).tolist(),
        "traj_um": (x[np.ix_(ti, traj_idx)] * 1e4).T.tolist(),
        "traj_is_dt": (traj_idx <= nfuel).tolist(),
        "peak": {
            "t_ns": float(t[k]),
            "xc_um": (dyn["XC"][k, ci] * 1e4).tolist(),
            "rho": dyn["R"][k, ci].tolist(),
            "te_ev": dyn["TE"][k, ci].tolist(),
            "ti_ev": dyn["TI"][k, ci].tolist(),
            "p_mbar": (dyn["PT"][k, ci] * 1e-12).tolist(),
            "is_dt": (ci < nfuel).tolist(),
        },
    }


if __name__ == "__main__":
    import sys
    d = json.loads(Path(sys.argv[1]).read_text())
    z = sys.argv[2] if len(sys.argv) > 2 else "fast"
    r = run_design(d, zoning=z, texit_ns=float(sys.argv[3]) if len(sys.argv) > 3 else None)
    r.pop("series", None)
    print(json.dumps(r, indent=1))
