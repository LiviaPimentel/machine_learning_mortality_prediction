"""Thin wrapper around BigQuery: run queries, read results, materialize work tables."""

from __future__ import annotations

import pandas as pd


class BigQueryRunner:
    """Runs SQL in the user's GCP project and writes work tables to one dataset.

    The MIMIC-IV source tables are only read (from `physionet-data`); every table this pipeline
    creates lives in `<project_id>.<work_dataset>` and is created with CREATE OR REPLACE, so
    re-running any step is safe.
    """

    def __init__(self, project_id: str, work_dataset: str, location: str = "US", client=None):
        from google.cloud import bigquery

        self.project_id = project_id
        self.work_dataset = work_dataset
        self.location = location
        self._bigquery = bigquery
        self.client = client or bigquery.Client(project=project_id)

    @classmethod
    def from_config(cls, cfg, client=None) -> "BigQueryRunner":
        return cls(cfg.project_id, cfg.work_dataset, cfg.location, client=client)

    def read_sql(self, query: str) -> pd.DataFrame:
        import pandas_gbq

        return pandas_gbq.read_gbq(query, project_id=self.project_id, dialect="standard")

    def run_sql(self, query: str):
        job = self.client.query(query)
        job.result()
        return job

    def create_work_dataset(self) -> None:
        dataset_id = f"{self.project_id}.{self.work_dataset}"
        dataset = self._bigquery.Dataset(dataset_id)
        dataset.location = self.location
        self.client.create_dataset(dataset, exists_ok=True)
        print(f"Dataset ready: {dataset_id}")

    def table_ref(self, table_name: str) -> str:
        """Fully qualified, backtick-quoted reference to a work table."""
        return f"`{self.project_id}.{self.work_dataset}.{table_name}`"

    def materialize(self, table_name: str, query: str) -> str:
        """CREATE OR REPLACE a work table from a SELECT and return its full name."""
        full_table = self.table_ref(table_name)
        sql = f"""
    CREATE OR REPLACE TABLE {full_table} AS
    {query}
    """
        print(f"Materializing: {self.project_id}.{self.work_dataset}.{table_name}")
        self.run_sql(sql)
        return f"{self.project_id}.{self.work_dataset}.{table_name}"
