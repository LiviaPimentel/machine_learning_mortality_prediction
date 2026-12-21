# ICU Mortality Prediction with MIMIC-IV

Code for predicting **in-hospital mortality of ICU patients** from the first 24 hours of
their stay, using **MIMIC-IV v3.1** on Google BigQuery. The project compares three ways of
representing temporal clinical data (static summaries, within-window trends, and
sub-window trajectories) across several classifiers, and extends the problem to
**survival analysis** (time to in-hospital death).

> **No patient data is included in this repository.** Running the code requires your own
> credentialed access to MIMIC-IV through PhysioNet (see [Data access](#data-access)).

## Pipeline at a glance

```mermaid
flowchart LR
    subgraph SRC["PhysioNet on BigQuery (read-only)"]
        HOSP[("mimiciv_3_1_hosp")]
        ICU[("mimiciv_3_1_icu")]
        DER[("mimiciv_3_1_derived")]
    end

    subgraph NB1["01 · Data engineering (Colab + BigQuery)"]
        COH["Cohort and labels"]
        FEAT["Feature tables<br/>vitals, labs, events,<br/>meds, scores"]
        CAT["Feature catalogs<br/>full / prediction-safe / windowed"]
        COH --> FEAT --> CAT
    end

    WORK[("BigQuery work dataset<br/>mimiciv_mortality_work")]
    FILES[/"Catalog files (git-ignored)<br/>*.parquet + feature metadata"/]

    subgraph NB2["02 · EDA"]
        EDA["Cohort and feature<br/>diagnostics"]
    end

    subgraph NB3["03 · Modelling (Colab, files only)"]
        CLS["Classification<br/>Models A / B / C"]
        SURV["Survival analysis<br/>KM / Aalen-Johansen / Cox"]
    end

    subgraph NB4["04 · Window sensitivity"]
        WIN["6 h / 12 h / 24 h / 48 h<br/>on the same patients"]
    end

    REP[/"Metrics, figures,<br/>model comparisons"/]

    HOSP & ICU & DER --> COH
    FEAT <-.-> WORK
    CAT --> FILES
    FILES --> EDA
    WORK -.-> EDA
    FILES --> CLS & SURV
    EDA -. informs design .-> CLS
    CLS -. test patients and<br/>hyperparameters .-> WIN
    SRC -.-> WIN
    CLS & SURV & WIN --> REP
```

Solid arrows show data flow and dotted arrows show supporting reads. The catalog files and
every other generated file contain or are derived from row-level data and stay out of version
control.

## Overview

| Item | Definition |
|---|---|
| Unit of analysis | One row per ICU stay (`stay_id`): each adult patient's **first** ICU stay, still in the ICU and alive at 24 h |
| Observation window | First **24 h** after ICU admission |
| Primary outcome | `label_hospital_mortality`: death during the hospital admission (`admissions.deathtime`) |
| Secondary outcomes | ICU mortality, 30-day mortality from ICU admission, 1-year mortality from hospital discharge |
| Split | Patient-grouped 60 / 20 / 20 train / validation / test (`GroupShuffleSplit` on `subject_id`) |

### Prediction setup

Predictions are made at 24 h after ICU admission (landmark design), for patients who are still
in the ICU at that time, using only data recorded up to that point. Anything after it,
including discharge and death fields, is excluded from the predictors to prevent leakage.

```mermaid
flowchart LR
    T0(["ICU admission<br/>t = 0 h"])
    subgraph OBS["Observation window · features computed here only"]
        direction LR
        W1["0–6 h"] --> W2["6–12 h"] --> W3["12–24 h"]
    end
    TP(["Prediction time<br/>t = 24 h"])
    subgraph FUT["Never used as predictors"]
        direction LR
        REST["Rest of ICU and<br/>hospital stay"] --> OUT{{"Outcome<br/>in-hospital death<br/>or discharge"}}
    end
    T0 --> W1
    W3 --> TP --> REST
```

### Feature representations compared

| Model | Question | Features |
|---|---|---|
| **A: static** | What is the patient's general state in the first 24 h? | `mean`, `min`, `max`, `std`, `n` per variable |
| **B: temporal** | How does the patient evolve within the first 24 h? | Model A + `first`, `last`, `delta`, `slope_per_hour` |
| **C: windowed** | What is the finer-grained trajectory? | `n`, `mean`, `min`, `max`, `last` in the 0–6 h, 6–12 h and 12–24 h sub-windows |

All three share the same baseline block (demographics, admission context, care unit) and the
same label. Only the representation of the time-varying variables changes.

## Repository structure

```text
.
├── notebooks/
│   ├── 01_mimiciv_data_engineering.ipynb    # Cohort, labels and feature engineering (BigQuery)
│   ├── 02_mimiciv_eda.ipynb                 # Exploratory data analysis
│   ├── 03_modelling_standalone_files.ipynb  # Model comparison, calibration, interpretation, survival
│   └── 04_window_sensitivity.ipynb          # Why 24 h: observation-window sensitivity analysis
├── src/mimic_mortality/                     # Python package used by notebooks 01, 02 and 04
│   ├── config.py                            # PipelineConfig: every methodological parameter
│   ├── bq.py                                # BigQuery runner (queries, work tables)
│   ├── cohort.py, features.py, temporal.py  # SQL builders for the cohort and feature blocks
│   ├── catalog.py, qc.py                    # Catalogs, prediction-safe columns, quality checks
│   ├── tuning.py, interpret.py              # Cross-validated tuning, SHAP and permutation importance
│   ├── window_sensitivity.py                # Helpers for notebook 04
│   └── sql/                                 # Parameterized SQL (cohort, features, catalogs, exploration)
├── tests/                                   # Offline tests of the SQL builders and column selection
├── pyproject.toml
├── .gitignore
├── CITATION.cff
├── LICENSE
└── README.md
```

## Notebooks

### 1. Data engineering: `01_mimiciv_data_engineering.ipynb`

Builds the analytical dataset in BigQuery, starting from the raw `hosp` and `icu` modules
and the `derived` concepts from the MIMIC Code Repository. Designed to run in Google Colab.
The SQL lives in `src/mimic_mortality/sql/`, and every parameter in `PipelineConfig`.

- **Cohort and labels** from `icustays`, `admissions` and `patients`, with an explicit
  exclusion funnel
- **Temporal features** for vital signs and laboratory tests, plus ICU events (inputs,
  outputs, procedures), respiratory support, vasoactive medications, hospital orders and
  microbiology, kidney function, urine output and renal replacement therapy
- **Windowed features** (0–6 h, 6–12 h, 12–24 h) for Model C, with physiologically
  implausible values set to missing before any statistic is computed
- **Severity scores** (SOFA, SAPS II, APS III, OASIS, LODS, SIRS), kept as a separate
  reference arm and excluded from the default predictor set
- **Leakage control**: identifiers, labels, discharge and death fields, and post-hoc coded
  diagnoses are removed from the prediction-safe tables
- **Sparsity pruning** of columns missing in more than 99 % of stays, sanity checks, and a
  feature-metadata table (source group and A/B/C tag per column)

**Cohort selection**

```mermaid
flowchart TD
    A["All ICU stays in MIMIC-IV v3.1<br/>n = 94,458"]
    B["Adults (age ≥ 18 at admission)<br/>n = 94,458"]
    C["First ICU stay per patient<br/>n = 65,366"]
    L["ICU stay of at least 24 h<br/>n = 51,845"]
    D["Final cohort: alive at the 24 h landmark<br/>n = 51,674 stays / patients"]
    E["In-hospital deaths<br/>n = 5,344 (10.3%)"]
    F["Survivors<br/>n = 46,330 (89.7%)"]
    X1["Excluded: 29,092 repeat<br/>ICU stays of the same patient"]
    X2["Excluded: 13,521 stays<br/>shorter than 24 h"]
    X3["Excluded: 171 deaths<br/>before 24 h"]
    A --> B --> C --> L --> D
    C -.-> X1
    L -.-> X2
    D -.-> X3
    D --> E & F
    style X1 fill:#f5f5f5,stroke:#999,stroke-dasharray: 4 3
    style X2 fill:#f5f5f5,stroke:#999,stroke-dasharray: 4 3
    style X3 fill:#f5f5f5,stroke:#999,stroke-dasharray: 4 3
```

Outputs, saved next to the notebook: `mimiciv_feature_catalog_full.parquet`,
`mimiciv_feature_catalog_prediction_safe_no_scores.parquet`,
`mimiciv_feature_catalog_windowed.parquet`, `mimiciv_feature_metadata.csv` and
`mimiciv_cohort_exclusion_funnel.csv`.

### 2. Exploratory data analysis: `02_mimiciv_eda.ipynb`

- **Part A, cohort level:** outcome rates and class imbalance, Table 1 by outcome, mortality by
  care unit and admission type, time to death, Kaplan-Meier curves, raw missingness,
  physiological plausibility, and measurement density over time (which informs the
  sub-window boundaries)
- **Part B, engineered features:** missingness, univariate AUROC per feature, static vs.
  temporal vs. windowed signal, severity-score benchmark, near-leakage and redundancy
  checks, PCA, and whether missingness itself is informative

### 3. Modelling: `03_modelling_standalone_files.ipynb`

Runs in Colab on the files produced by notebook 01. It does not query BigQuery and does not
need the repository: its helper code is written to disk by the notebook itself.

```mermaid
flowchart TD
    IN[/"Prediction-safe catalogs<br/>+ feature metadata"/]
    IN --> A["Model A · static<br/>mean, min, max, std, n"]
    IN --> B["Model B · temporal<br/>A + first, last, delta, slope"]
    IN --> C["Model C · windowed<br/>stats per sub-window<br/>0–6 h · 6–12 h · 12–24 h"]

    A & B & C --> SPLIT["Single patient-grouped split<br/>train 60% · val 20% · test 20%<br/>same patients for A, B and C"]

    SPLIT --> CV

    subgraph CV["5-fold CV on train + validation"]
        direction LR
        K["Classifier<br/>LogReg · RF · HistGB · XGBoost"] --> H["Random search of<br/>hyperparameters"] --> R["One-standard-error<br/>rule on AUPRC"]
    end

    CV --> SEL["Best classifier per model<br/>refitted on train + validation"]
    SEL --> TEST["Held-out test set<br/>evaluated once"]
    TEST --> EV1["Discrimination<br/>AUROC · AUPRC"]
    TEST --> EV2["Calibration<br/>Brier · reliability curve"]
    TEST --> EV3["A vs B vs C and vs severity scores<br/>paired bootstrap CI"]
    TEST --> EV4["Interpretation<br/>SHAP · permutation importance"]
```

- **Preprocessing**, inside each pipeline so it is fitted on training folds only: median
  imputation with missingness indicators, one-hot encoding, and (for logistic regression,
  as part of the search) winsorizing and correlation filtering
- **Classifiers:** Logistic Regression, Random Forest, Gradient Boosting
  (`HistGradientBoostingClassifier`) and XGBoost
- **Hyperparameter selection** by 5-fold cross-validation grouped by patient and stratified by
  outcome on the development set (train + validation), choosing the simplest configuration
  within one standard error of the best mean AUPRC. Results are checkpointed, so an
  interrupted run resumes where it stopped
- **Evaluation** on the test set, once: AUROC, AUPRC and Brier score with bootstrap confidence
  intervals, calibration curves, paired bootstrap comparisons between A, B and C and against
  the severity scores, and a sensitivity analysis excluding deaths shortly after the window
- **Interpretation:** SHAP values and grouped permutation importance per clinical variable
- **Survival analysis:** Kaplan-Meier, cumulative incidence of death with discharge as a
  competing event (Aalen-Johansen), and a Cox model on the Model A features with the penalty
  chosen by cross-validation, compared with A/B/C by C-index

### 4. Window sensitivity: `04_window_sensitivity.ipynb`

Checks the choice of a 24 h observation window with data from the study itself:

- **Attrition:** how many stays and deaths are left out when the prediction is made at 6, 12,
  24, 48 or 72 h (aggregate counts only)
- **Performance by window:** features rebuilt for 6, 12, 24 and 48 h in separate BigQuery
  datasets and compared on the **same patients** (alive and in the ICU at 48 h), with the test
  patients of notebook 03 excluded

It needs `test_subject_ids.csv` and `selected_clf_params_24h.json`, written by notebook 03 to
`model_comparison_outputs/`.

## Data access

This project uses [MIMIC-IV v3.1](https://physionet.org/content/mimiciv/), a restricted-access
database. To run the code you need to:

1. Become a **credentialed user** on [PhysioNet](https://physionet.org/) and complete the
   required human-subjects research training (CITI).
2. Sign the **data use agreement** for MIMIC-IV.
3. [Link your PhysioNet account to Google Cloud](https://physionet.org/settings/cloud/) and
   request access to MIMIC-IV on BigQuery.
4. Have a Google Cloud project with billing enabled. Queries run there, and the source tables
   stay in the public `physionet-data` project.

Following the PhysioNet data use agreement, this repository contains **code only**. Do not
commit raw data, derived tables, row-level outputs, or results that describe small groups of
patients.

## Setup

**Requirements:** Python 3.10+ and access to Google BigQuery (see above).

### Google Colab (recommended)

1. Copy the whole repository folder to Google Drive, up to three folders below `My Drive`.
2. Open the notebooks from `notebooks/`. The first cell of notebooks 01, 02 and 04 mounts
   Drive and finds the project folder (set `REPO_DIR` by hand if you keep more than one copy).
3. Replace `SEU_PROJECT_ID` in that cell with your Google Cloud project, and authenticate when
   prompted.

Notebook 03 only needs the files produced by notebook 01: set `DRIVE_DIR` in its first cell to
the folder that holds them.

### Local

```bash
git clone https://github.com/LiviaPimentel/machine_learning_mortality_prediction.git
cd machine_learning_mortality_prediction
python -m venv .venv && source .venv/bin/activate
pip install -e ".[modelling,dev]"
gcloud auth application-default login
export GCP_PROJECT_ID="your-gcp-project-id"
pytest   # offline tests: no BigQuery access or MIMIC-IV data needed
```

## How to run

Run the notebooks in order:

1. **`01_mimiciv_data_engineering.ipynb`**: materializes intermediate tables in a BigQuery
   dataset called `mimiciv_mortality_work` inside your project and saves the feature catalogs
   in `notebooks/`.
2. **`02_mimiciv_eda.ipynb`** (optional): exploratory analysis of the cohort and the
   engineered features. Reads the catalogs from `notebooks/` and the cohort from BigQuery.
3. **`03_modelling_standalone_files.ipynb`**: reads the catalogs from `DRIVE_DIR` and writes
   results to `model_comparison_outputs/` inside it. Run first with `QUICK_MODE = True` as a
   smoke test, then with `QUICK_MODE = False` for the full run (several hours).
4. **`04_window_sensitivity.ipynb`** (optional): run after notebook 03 in full mode. If
   notebook 03 used a folder other than `notebooks/`, copy `test_subject_ids.csv` and
   `selected_clf_params_24h.json` to `notebooks/model_comparison_outputs/`.

Main parameters (`PipelineConfig` in `src/mimic_mortality/config.py`; pass them in notebook 01,
Section 2, e.g. `PipelineConfig(first_icu_stay_only=False)`):

| Parameter | Default | Meaning |
|---|---|---|
| `obs_hours` | `24` | Observation window after ICU admission |
| `main_label` | `label_hospital_mortality` | Outcome used for classification |
| `first_icu_stay_only` | `True` | Keep only each patient's first ICU stay |
| `min_icu_los_hours_for_inclusion` | `24` | Exclude ICU stays shorter than this (landmark design) |
| `exclude_death_before_landmark` | `True` | Exclude patients who die before the landmark |
| `min_n_for_trajectory` | `2` | Minimum measurements for `delta` and `slope_per_hour` |
| `max_missing_rate` | `0.99` | Columns missing above this rate are pruned |

## Limitations

- **Single center:** MIMIC-IV comes from one academic hospital (Beth Israel Deaconess Medical
  Center, Boston), and no external validation is performed.
- **No coded diagnoses:** coded diagnoses are excluded to avoid leakage, so the models do not see
  an explicit reason for admission.
- **Landmark cohort:** patients who die or leave the ICU in the first 24 h are not covered by
  the models; notebook 04 quantifies how many they are.
- **Plausibility ranges:** the ranges are a reasonable starting set and should be reviewed
  against a clinical reference. They are applied only to the windowed (Model C) features.
- **Post-discharge outcomes:** these depend on MIMIC-IV's death-linkage data, which is censored
  one year after discharge.

## Citation

If you use this code, please cite it using the **"Cite this repository"** button (generated
from `CITATION.cff`). Please also cite MIMIC-IV and PhysioNet as required by the data
providers:

- Johnson, A. E. W., Bulgarelli, L., Shen, L., et al. *MIMIC-IV, a freely accessible
  electronic health record dataset.* Scientific Data 10, 1 (2023).
  https://doi.org/10.1038/s41597-022-01899-x
- Johnson, A., Bulgarelli, L., Pollard, T., et al. *MIMIC-IV (version 3.1).* PhysioNet (2024).
  See the [dataset page](https://physionet.org/content/mimiciv/3.1/) for the DOI.
- Goldberger, A., et al. *PhysioBank, PhysioToolkit, and PhysioNet.* Circulation 101(23),
  e215–e220 (2000).

## License

The code in this repository is released under the [MIT License](LICENSE).
MIMIC-IV data is **not** included and is governed by the
[PhysioNet Credentialed Health Data License](https://physionet.org/about/licenses/physionet-credentialed-health-data-license-150/).

## Authors

- **Livia Fragoso Pimentel**
- **Adriano Kamimura Suzuki** (advisor)
