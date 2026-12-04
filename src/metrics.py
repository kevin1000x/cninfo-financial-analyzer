"""
Metrics Module
Calculates TNI (Tone-Normalized Innovation) and performance metrics

Reference: Financial research methodology for tone vs. performance analysis
"""

import pandas as pd
from typing import Dict
from loguru import logger


class MetricsCalculator:
    """
    Calculator for financial performance and TNI metrics
    """

    def __init__(self, config: Dict):
        """
        Initialize metrics calculator

        Args:
            config: Configuration dictionary
        """
        self.config = config['metrics']
        self.performance_indicators = self.config.get('performance_indicators', ['roa', 'ocf'])
        self.standardization = self.config.get('standardization', 'zscore')
        self.missing_strategy = self.config.get('missing_data_strategy', 'skip')

        logger.info(f"Metrics Calculator initialized: {self.performance_indicators}")

    def standardize_series(self, series: pd.Series, method: str = 'zscore') -> pd.Series:
        """
        Standardize a series using specified method

        Args:
            series: Input series
            method: 'zscore' or 'minmax'

        Returns:
            Standardized series
        """
        if method == 'zscore':
            # Z-score normalization: (x - mean) / std
            mean = series.mean()
            std = series.std()

            if pd.notna(std) and std == 0:
                logger.warning("Standard deviation is 0, returning zeros")
                return series * 0.0

            standardized = (series - mean) / std

        elif method == 'minmax':
            # Min-max normalization: (x - min) / (max - min)
            min_val = series.min()
            max_val = series.max()

            if pd.notna(max_val) and max_val == min_val:
                logger.warning("Min equals max, returning zeros")
                return series * 0.0

            standardized = (series - min_val) / (max_val - min_val)

        else:
            raise ValueError(f"Unknown standardization method: {method}")

        return standardized

    def calculate_performance_change(self,
                                     financial_data: pd.DataFrame,
                                     metric: str = 'roa') -> pd.Series:
        """
        Calculate year-over-year change in performance metric

        Args:
            financial_data: DataFrame with columns [stock_code, year, metric]
            metric: Performance metric to calculate change for

        Returns:
            Series of metric changes
        """
        if metric not in financial_data.columns:
            return pd.Series(float('nan'), index=financial_data.index, name=f'{metric}_change')

        codes = financial_data['stock_code']
        years = pd.to_numeric(financial_data['year'], errors='coerce')
        current = pd.to_numeric(financial_data[metric], errors='coerce')
        annual = pd.DataFrame({'stock_code': codes, 'year': years, metric: current})
        keys = ['stock_code', 'year']
        annual = annual.dropna(subset=keys).drop_duplicates()
        if annual.duplicated(keys).any():
            raise ValueError(f"Conflicting {metric} values for the same stock_code and year")

        prior_keys = pd.MultiIndex.from_arrays([codes, years - 1])
        prior = annual.set_index(keys)[metric].reindex(prior_keys)
        change = current - prior.set_axis(financial_data.index)
        return change.replace([float('inf'), -float('inf')], float('nan')).rename(f'{metric}_change')

    def calculate_performance_score(self,
                                    financial_data: pd.DataFrame,
                                    primary_metric: str = 'roa',
                                    secondary_metric: str = 'ocf') -> pd.Series:
        """
        Calculate composite performance score

        Uses primary metric (ROA change) if available,
        falls back to secondary (OCF change) if missing

        Args:
            financial_data: DataFrame with financial metrics
            primary_metric: Primary performance metric
            secondary_metric: Fallback metric

        Returns:
            Series of performance scores
        """
        primary = self.calculate_performance_change(financial_data, primary_metric)
        secondary = self.calculate_performance_change(financial_data, secondary_metric)
        return primary.fillna(secondary)

    def calculate_tni(self,
                      tone_scores: pd.Series,
                      performance_scores: pd.Series) -> pd.Series:
        """
        Calculate Tone-Normalized Innovation (TNI)

        Formula:
            TNI = Standardized_Tone × (-1) × Standardized_Performance

        Interpretation:
        - High TNI: Positive tone but declining performance (potential innovation narrative)
        - Low TNI: Negative tone but improving performance (conservative reporting)

        Args:
            tone_scores: Series of raw tone scores
            performance_scores: Series of performance change scores

        Returns:
            Series of TNI scores
        """
        return self._tni_metrics(tone_scores, performance_scores)['tni']

    def _tni_metrics(self, tone_scores: pd.Series, performance_scores: pd.Series) -> pd.DataFrame:
        tone, performance = tone_scores.align(performance_scores, join='inner')
        paired = tone.notna() & performance.notna()
        tone_normalized = self.standardize_series(tone.where(paired), self.standardization)
        perf_normalized = self.standardize_series(performance.where(paired), self.standardization)
        return pd.DataFrame({
            'tone_normalized': tone_normalized,
            'perf_score_normalized': perf_normalized,
            'tni': -tone_normalized * perf_normalized,
        })

    def merge_tone_and_financial(self,
                                 tone_results: pd.DataFrame,
                                 financial_data: pd.DataFrame) -> pd.DataFrame:
        """
        Merge tone analysis results with financial data

        Args:
            tone_results: DataFrame with tone analysis results
            financial_data: DataFrame with financial metrics

        Returns:
            Merged DataFrame
        """
        # Ensure key columns exist
        tone_key = ['stock_code', 'year']
        financial_key = ['stock_code', 'year']

        if not all(col in tone_results.columns for col in tone_key):
            logger.error("Tone results missing required columns")
            return pd.DataFrame()

        if not all(col in financial_data.columns for col in financial_key):
            logger.error("Financial data missing required columns")
            return pd.DataFrame()

        # Merge on stock_code and year
        merged = pd.merge(
            tone_results,
            financial_data.drop_duplicates(),
            on=['stock_code', 'year'],
            how='left',
            suffixes=('', '_financial'),
            validate='many_to_one',
        )

        logger.info(f"Merged data: {len(merged)} rows")

        return merged

    def calculate_all_metrics(self,
                              tone_results: pd.DataFrame,
                              financial_data: pd.DataFrame) -> pd.DataFrame:
        """
        Calculate all metrics including TNI

        Args:
            tone_results: DataFrame with tone analysis results
                Required columns: stock_code, year, tone_raw
            financial_data: DataFrame with financial metrics
                Required columns: stock_code, year, roa, ocf (optional)

        Returns:
            DataFrame with all calculated metrics
        """
        # Performance changes must be computed on the FULL financial series
        # (all years available for each company) BEFORE merging with tone
        # results. Tone results typically cover only the target years; if the
        # merge happened first, every company's first row would lose its
        # prior-year baseline and its YoY change would be NaN.
        financial = financial_data.copy()
        changes = {
            metric: self.calculate_performance_change(financial, metric)
            for metric in dict.fromkeys([*self.performance_indicators, 'roa', 'ocf'])
        }
        for metric in self.performance_indicators:
            if metric in financial or f'{metric}_change' in financial:
                financial[f'{metric}_change'] = changes[metric]
        financial['perf_score'] = changes['roa'].fillna(changes['ocf'])

        # Merge datasets
        df = self.merge_tone_and_financial(tone_results, financial)

        if df.empty:
            logger.error("Failed to merge data")
            return pd.DataFrame()

        # Handle missing data according to configured strategy
        df = self.handle_missing_data(df)

        tni_metrics = self._tni_metrics(df['tone_raw'], df['perf_score'])
        df[tni_metrics.columns] = tni_metrics

        logger.info(f"Calculated all metrics for {len(df)} observations")

        return df

    def generate_summary_statistics(self, metrics_df: pd.DataFrame) -> Dict:
        """
        Generate summary statistics for calculated metrics

        Args:
            metrics_df: DataFrame with calculated metrics

        Returns:
            Dictionary of summary statistics
        """
        summary = {
            'total_observations': len(metrics_df),
            'tone_stats': {},
            'performance_stats': {},
            'tni_stats': {}
        }

        # Tone statistics
        if 'tone_raw' in metrics_df.columns:
            tone = metrics_df['tone_raw'].dropna()
            summary['tone_stats'] = {
                'mean': tone.mean(),
                'std': tone.std(),
                'min': tone.min(),
                'max': tone.max(),
                'median': tone.median()
            }

        # Performance statistics
        if 'perf_score' in metrics_df.columns:
            perf = metrics_df['perf_score'].dropna()
            summary['performance_stats'] = {
                'mean': perf.mean(),
                'std': perf.std(),
                'min': perf.min(),
                'max': perf.max(),
                'median': perf.median()
            }

        # TNI statistics
        if 'tni' in metrics_df.columns:
            tni = metrics_df['tni'].dropna()
            summary['tni_stats'] = {
                'mean': tni.mean(),
                'std': tni.std(),
                'min': tni.min(),
                'max': tni.max(),
                'median': tni.median(),
                'positive_count': (tni > 0).sum(),
                'negative_count': (tni < 0).sum()
            }

        return summary

    def handle_missing_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Handle missing data according to configured strategy

        Args:
            df: DataFrame with potential missing values

        Returns:
            DataFrame with handled missing values
        """
        if self.missing_strategy == 'skip':
            # A report with a tone but no financial baseline is still exportable.
            return df.dropna(subset=['tone_raw']).copy()

        if self.missing_strategy in ('interpolate', 'forward_fill'):
            # A derived YoY must come from two observed annual values.
            columns = df.columns.drop(['stock_code', 'year', 'perf_score'], errors='ignore')
            columns = columns[~columns.astype(str).str.endswith('_change')]
            df = df.copy()
            if self.missing_strategy == 'forward_fill':
                df[columns] = df.groupby('stock_code')[columns].ffill()
            else:
                numeric = df[columns].select_dtypes(include='number').columns
                df[numeric] = df.groupby('stock_code')[numeric].transform(
                    lambda s: s.interpolate(method='linear')
                )

        return df


def load_financial_data_from_csv(csv_path: str) -> pd.DataFrame:
    """
    Load financial data from CSV file

    Expected columns: stock_code, year, roa, ocf, etc.

    Args:
        csv_path: Path to CSV file

    Returns:
        DataFrame with financial data
    """
    try:
        df = pd.read_csv(csv_path, encoding='utf-8-sig')

        # Normalize column names
        df.columns = df.columns.str.lower().str.strip()

        # Ensure required columns exist
        required = ['stock_code', 'year']
        if not all(col in df.columns for col in required):
            logger.error(f"CSV missing required columns: {required}")
            return pd.DataFrame()

        # Normalize stock codes
        df['stock_code'] = df['stock_code'].apply(lambda x: str(x).zfill(6))

        logger.info(f"Loaded financial data: {len(df)} rows")

        return df

    except Exception as e:
        logger.error(f"Failed to load financial data: {e}")
        return pd.DataFrame()
