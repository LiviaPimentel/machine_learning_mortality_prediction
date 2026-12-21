"""Pipeline configuration.

Every methodological choice lives here as a named, documented value, so a change is made in
one place and recorded in version control instead of being hand-edited inside SQL.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _default_project_id() -> str:
    return os.environ.get("GCP_PROJECT_ID", "SEU_PROJECT_ID")


@dataclass
class PipelineConfig:
    # --- Google Cloud / BigQuery -------------------------------------------------------------
    # Project where BigQuery jobs run and work tables are written. MIMIC-IV itself stays under
    # `physionet-data`. Read from the GCP_PROJECT_ID environment variable by default.
    project_id: str = field(default_factory=_default_project_id)
    work_dataset: str = "mimiciv_mortality_work"
    location: str = "US"

    hosp: str = "physionet-data.mimiciv_3_1_hosp"
    icu: str = "physionet-data.mimiciv_3_1_icu"
    derived: str = "physionet-data.mimiciv_3_1_derived"

    # --- Prediction setup ----------------------------------------------------------------------
    # Prediction window after ICU admission (hours).
    obs_hours: int = 24
    # Main label used for binary classification.
    main_label: str = "label_hospital_mortality"

    # --- Cohort definition ---------------------------------------------------------------------
    min_age: int = 18
    # Restrict the cohort to each patient's first ICU stay. If False, the cohort contains
    # correlated rows from the same patient (the grouped split still prevents leakage).
    first_icu_stay_only: bool = True
    # If set (e.g. to obs_hours), ICU stays shorter than this are EXCLUDED. If None they are kept
    # and flagged via `stay_shorter_than_obs_window`.
    # 24 = landmark design: the prediction is made at hour 24, for patients still in the ICU.
    min_icu_los_hours_for_inclusion: int | None = 24
    # With a minimum stay set, also exclude patients whose recorded death time falls before it
    # (nothing is left to predict for them at the prediction time).
    exclude_death_before_landmark: bool = True

    # --- Temporal features ---------------------------------------------------------------------
    # Minimum measurements in the window before order-dependent statistics (delta,
    # slope_per_hour) are trusted. Below this they are NULL instead of a misleading value.
    min_n_for_trajectory: int = 2
    temporal_stats: tuple[str, ...] = (
        "n", "mean", "min", "max", "std", "first", "last", "delta", "slope_per_hour",
    )

    # Prediction-safe columns missing in more than this fraction of stays are pruned
    # (kept in the full catalog for audit).
    max_missing_rate: float = 0.99

    # Physiologically plausible ranges (inclusive). Values outside are set to NULL before any
    # statistic is computed. TODO(Lívia): review against a clinical reference.
    plausible_ranges_vitals: dict[str, tuple[float, float]] = field(default_factory=lambda: {
        "heart_rate": (20, 250),      # bpm
        "resp_rate": (4, 60),         # breaths/min
        "sbp": (40, 260),             # mmHg
        "dbp": (10, 180),             # mmHg
        "mbp": (20, 200),             # mmHg
        "sbp_ni": (40, 260),
        "dbp_ni": (10, 180),
        "mbp_ni": (20, 200),
        "spo2": (40, 100),            # %
        "temperature": (28, 43),      # Celsius
        "glucose": (20, 1000),        # mg/dL
    })
    plausible_ranges_labs: dict[str, tuple[float, float]] = field(default_factory=lambda: {
        "potassium": (1.0, 10.0),     # mEq/L
        "sodium": (100, 190),         # mEq/L
        "creatinine": (0.05, 25.0),   # mg/dL
        "glucose": (10, 2000),        # mg/dL
        "wbc": (0.0, 200.0),          # K/uL
        "hemoglobin": (1.0, 25.0),    # g/dL
        "platelet": (0.0, 2000.0),    # K/uL
        "lactate": (0.0, 30.0),       # mmol/L
        "ph": (6.5, 8.0),
    })

    # --- Derived lab tables used for temporal features -----------------------------------------
    # Columns excluded from each table before computing statistics (identifiers, timestamps).
    lab_table_excludes: dict[str, list[str]] = field(default_factory=lambda: {
        "chemistry": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "complete_blood_count": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "coagulation": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "enzyme": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "blood_differential": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "cardiac_marker": ["subject_id", "hadm_id", "charttime", "specimen_id"],
        "bg": ["subject_id", "hadm_id", "charttime", "specimen"],
    })
    vitals_exclude: list[str] = field(default_factory=lambda: [
        "subject_id", "stay_id", "charttime", "temperature_site",
    ])

    # --- Model C: window-extension features ----------------------------------------------------
    window_bins: list[tuple[int, int, str]] = field(default_factory=lambda: [
        (0, 6, "0_6h"), (6, 12, "6_12h"), (12, 24, "12_24h"),
    ])
    window_stats: list[str] = field(default_factory=lambda: ["n", "mean", "min", "max", "last"])
    # Curated base variables: "vital_<column>" for vitalsign, "lab_<table>_<column>" for labs.
    window_base_vars: list[str] = field(default_factory=lambda: [
        "vital_heart_rate", "vital_resp_rate", "vital_sbp", "vital_dbp", "vital_mbp",
        "vital_spo2", "vital_temperature", "vital_glucose",
        "lab_chemistry_creatinine", "lab_chemistry_bun", "lab_chemistry_potassium",
        "lab_chemistry_sodium", "lab_chemistry_bicarbonate", "lab_chemistry_glucose",
        "lab_complete_blood_count_wbc", "lab_complete_blood_count_hemoglobin",
        "lab_complete_blood_count_platelet",
        "lab_coagulation_inr", "lab_coagulation_pt",
        "lab_bg_lactate", "lab_bg_ph", "lab_bg_pao2fio2ratio",
    ])
    hourly_base_vars: list[str] | None = None      # None = mesma lista do Modelo C (window_base_vars)
    hourly_bin_hours: int = 1                      # largura do bin em horas
    hourly_apply_plausibility: bool = False        # False = igual às features de A/B (filtro desligado)

    # --- Vasoactive agents (derived tables, one per drug) --------------------------------------
    vaso_tables: list[str] = field(default_factory=lambda: [
        "norepinephrine", "epinephrine", "dopamine", "phenylephrine",
        "vasopressin", "dobutamine", "milrinone",
    ])

    # --- Column groups used to build the prediction-safe tables --------------------------------
    id_cols: list[str] = field(default_factory=lambda: ["subject_id", "hadm_id", "stay_id"])
    label_cols: list[str] = field(default_factory=lambda: [
        "label_hospital_mortality",
        "label_icu_mortality",
        "label_30d_mortality_from_icu_intime",
        "label_1y_mortality_from_hosp_discharge",
    ])
    # Known only after the prediction time, or used to build the labels.
    leakage_or_future_cols: list[str] = field(default_factory=lambda: [
        "deathtime", "dod", "dischtime", "discharge_location", "hospital_expire_flag",
        "icu_outtime", "los_icu", "los_hospital",
        # Total ICU length of stay (icu_outtime - icu_intime): known only at ICU discharge,
        # i.e. after the prediction time.
        "icu_los_hours",
        # Last ICU unit of the stay: it can change after the observation window.
        "last_careunit",
    ])
    # Raw timestamps. They are shifted per patient by de-identification and are nearly unique,
    # so as categorical predictors they only add noise.
    timestamp_cols: list[str] = field(default_factory=lambda: [
        "icu_intime", "admittime", "edregtime", "edouttime",
    ])
    # MIMIC-IV de-identification artifacts, not clinical information. anchor_year is shifted per
    # patient (2100-2200) and anchor_age is the age in that shifted year. Age enters the models
    # as admission_age.
    deidentification_cols: list[str] = field(default_factory=lambda: [
        "anchor_age", "anchor_year", "anchor_year_group",
    ])
    # Kept in the catalogs for cohort description and sensitivity analyses, not as predictors.
    # stay_shorter_than_obs_window flags stays that ended (death or discharge) within obs_hours;
    # patient_icu_stay_seq is always 1 when first_icu_stay_only=True.
    analysis_only_cols: list[str] = field(default_factory=lambda: [
        "stay_shorter_than_obs_window", "patient_icu_stay_seq",
    ])
    # Calibrated mortality probabilities: kept out of the A/B/C feature-engineering experiments.
    near_leakage_score_cols: list[str] = field(default_factory=lambda: [
        "score_sapsii_prob", "score_oasis_prob", "score_apsiii_prob",
    ])

    @property
    def non_predictor_cols(self) -> list[str]:
        """Columns never used as predictors, besides identifiers, labels and post-hoc fields."""
        return (self.leakage_or_future_cols + self.deidentification_cols
                + self.timestamp_cols + self.analysis_only_cols)
    
    @property
    def hourly_vars(self) -> list[str]:
        return list(self.window_base_vars if self.hourly_base_vars is None else self.hourly_base_vars)
    
    @property
    def lab_tables(self) -> list[str]:
        return list(self.lab_table_excludes)

    def template_params(self) -> dict:
        """Parameters available to every SQL template."""
        return {
            "hosp": self.hosp,
            "icu": self.icu,
            "derived": self.derived,
            "obs_hours": self.obs_hours,
            "main_label": self.main_label,
            "min_age": self.min_age,
        }