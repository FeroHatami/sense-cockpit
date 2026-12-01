# Which wavelength is most efficient?

**351 nm, clearly. More energy at longer wavelength does not pay off.**

| λ | ρ̄R (g/cm²) | Laser energy | Absorbed | ρ̄R per MJ |
|---|---|---|---|---|
| 351 nm | 1.228 | 1.00 MJ | 50 % | 1.23 |
| 527 nm | 1.039 | 1.50 MJ | 49 % | 0.69 |
| 1053 nm | 0.763 | 1.82 MJ | 55 % | 0.42 |

(Scoring zoning, unmodified MULTI-IFE. Gold pusher, aluminium ablator, Kidder-type pulse; the 1053 nm target adds a gold absorption coat.)

With 50 % more energy, 527 nm reaches 15 % less ρ̄R; with 83 % more energy, 1053 nm reaches 38 % less. At equal energy (1.0 MJ, pulse rescaled) the ranking is 1.21 / 0.82 / 0.52 g/cm²; re-optimising at 1.0 MJ changes this little (527 nm: 0.87).

Physics: the critical density scales as 1/λ², so 1053 nm light is stopped at a density 9 times lower than 351 nm light, far from the ablation front. Inverse-bremsstrahlung absorption there is weak: 30 % on aluminium. A high-Z gold coat restores absorption (55 %), but ablation pressure scales roughly as (I/λ)^(2/3), so the absorbed energy still drives less compression: 2.45 / 1.41 / 0.76 g/cm² per absorbed MJ. Power (330 TW) and the 15 ns window are capped, so extra energy cannot become extra pressure.
