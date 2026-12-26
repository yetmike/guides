# Which programming language to choose in 2027

Companion files for the video. The tier list in the film comes from `score.py`; the survey numbers behind it come from the two raw-data scripts.
Plain Python 3, standard library only. No installs.

## 1. The tier list and the stress test

```sh
python3 -I score.py
```

It scores 13 languages on 9 criteria (0 to 10 each, equal weights), then tries 100,000 random weightings of the same criteria.
Expected output (first rows):

```
             score    used   love   pull future   jobs    pay   safe  aiuse  speed   win%  top3%  top5%
Rust            70     2.2   10.0   10.0    8.6    0.0    7.0   10.0    5.5    9.9   50.7   79.5   91.7
TypeScript      66     6.8    5.5    3.7   10.0    4.0    6.7    7.0   10.0    5.6   12.3   72.6   90.6
Python          65     9.3    4.7    2.7    7.2   10.0    6.2   10.0    8.8    0.0   31.4   64.9   80.7
Go              61     1.9    4.4    8.1    4.6    2.4   10.0   10.0    6.1    7.6    3.8   44.4   83.5
```

The random weightings use a random seed, so the last three columns move by a few tenths between runs.
Change the weights or the numbers in the `D` table and run it again: that is the point.

Where each column comes from:

| Column | Source |
|---|---|
| used, love, pull, pay, aiuse | Stack Overflow Developer Survey 2026 raw data (`stackoverflow.py`) |
| future | JetBrains Language Promise Index |
| jobs | Oxylabs, share of US job ads that name the language (under 5% is not published, set to 2.5) |
| speed | run time against C from Pereira et al. (order of size only, the method is disputed) |
| safe | our own judgement: 1 memory safe, 0.7 memory safe but on npm, 0 for C and C++ |

## 2. Stack Overflow numbers

Download the 2026 raw data from https://survey.stackoverflow.co/ (ODbL 1.0), unzip it, then:

```sh
python3 -I stackoverflow.py survey_results_public.csv
```

It prints, per language: used %, want %, want to keep %, the join/leave ratio from the film (people who want in, divided by users who don't pick it again), and median pay for US and EU developers who code as their main job.

## 3. JetBrains numbers

Download the State of Developer Ecosystem 2026 raw data from JetBrains, then:

```sh
python3 -I jetbrains.py developer_ecosystem_2026_external.csv
```

It prints weighted shares: languages used, main language, and the language people plan to adopt next.

## Caveats

- `score.py` was run for this folder. The two raw-data scripts were run on the 2026 files when the film was made; column names can change in next year's survey.
- Pay numbers need at least 25 answers per language; smaller groups print `-`.
- Love, pull and future all measure enthusiasm, so Rust wins most weightings. Weight jobs higher and Python wins.
