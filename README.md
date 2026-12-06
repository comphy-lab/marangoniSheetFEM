# The Marangoni route to liquid sheet rupture — Code repository

This repository contains the numerical simulation codes used in the study
*The Marangoni route to liquid sheet rupture*.

## Description of the codes

- **`fullmodel.py`** — Simulates the liquid sheet dynamics across the
  $\beta$–$Pe$ parameter space for fixed values of $Oh$ and $r_h$.

- **`fullModel_02.py`** — Uses exactly the same code as `fullmodel.py` to explore
  the $\beta$–$r_h$ parameter space for fixed values of $Pe$ and $Oh$.

- **`fullModel_03.py`** — An enhanced version of the numerical code
  designed to resolve extreme sheet thinning while maintaining numerical
  stability over approximately four orders of magnitude in film thickness.
