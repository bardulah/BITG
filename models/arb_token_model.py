#!/usr/bin/env python3
"""
ARB Token Economic Model
========================

A comprehensive economic model for Arbitrum's ARB token over a 5-10 year horizon.
This model simulates token supply dynamics, value accrual mechanisms, demand drivers,
and performs Monte Carlo simulations to project price scenarios.

Author: BITG Investment Research
Date: 2024
"""

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from dataclasses import dataclass
from typing import Tuple, Dict, List
import warnings
warnings.filterwarnings('ignore')

# Set random seed for reproducibility
np.random.seed(42)

# =============================================================================
# CONFIGURATION AND CONSTANTS
# =============================================================================

@dataclass
class TokenomicsConfig:
    """ARB Token supply and vesting configuration"""

    # Initial supply parameters
    INITIAL_SUPPLY: float = 10_000_000_000  # 10 billion ARB
    DAO_TREASURY: float = 3_500_000_000     # 3.5 billion ARB

    # Vesting schedule parameters
    MONTHLY_UNLOCK_RATE: float = 92_630_000  # 92.63M ARB per month
    MONTHLY_UNLOCK_PCT: float = 0.0093       # 0.93% of max supply
    VESTING_END_DATE: str = "2027-03"        # March 2027

    # Initial circulating supply (as of late 2024)
    INITIAL_CIRCULATING: float = 3_500_000_000  # ~3.5B circulating

    # Protocol parameters
    SEQUENCER_ANNUAL_REVENUE: float = 25_000_000  # $25M annual

    # Simulation parameters
    YEARS: int = 10
    MONTHS: int = 120
    N_SIMULATIONS: int = 1000


@dataclass
class MarketConfig:
    """Market and pricing configuration"""

    # Current market conditions (late 2024)
    CURRENT_PRICE: float = 0.80  # USD per ARB
    CURRENT_MARKET_CAP: float = 2_800_000_000  # ~$2.8B

    # Risk-free rate for Sharpe calculation
    RISK_FREE_RATE: float = 0.04  # 4% annual

    # Volatility parameters (annualized)
    BASE_VOLATILITY: float = 0.80  # 80% annual volatility
    BULL_VOLATILITY: float = 0.90
    BEAR_VOLATILITY: float = 1.00


# =============================================================================
# TOKEN SUPPLY MODEL
# =============================================================================

class TokenSupplyModel:
    """
    Models ARB token supply dynamics including vesting unlocks,
    DAO treasury releases, and inflation schedules.
    """

    def __init__(self, config: TokenomicsConfig):
        self.config = config

    def calculate_vesting_schedule(self) -> pd.DataFrame:
        """
        Calculate monthly token unlocks through the vesting period.

        The vesting schedule includes:
        - Team tokens (12.13% of supply)
        - Investor tokens (17.53% of supply)
        - Advisor tokens (1.15% of supply)

        Total vested: ~30.81% of supply over ~4 years
        """
        months = np.arange(self.config.MONTHS)

        # Vesting ends in March 2027 (~30 months from late 2024)
        vesting_months = 30

        # Monthly unlocks during vesting period
        unlocks = np.zeros(self.config.MONTHS)
        unlocks[:vesting_months] = self.config.MONTHLY_UNLOCK_RATE

        # Cumulative unlocks
        cumulative_unlocks = np.cumsum(unlocks)

        return pd.DataFrame({
            'month': months,
            'monthly_unlock': unlocks,
            'cumulative_unlock': cumulative_unlocks
        })

    def calculate_circulating_supply(self) -> pd.DataFrame:
        """
        Calculate total circulating supply over time.

        Components:
        1. Initial circulating supply
        2. Vesting unlocks
        3. DAO treasury emissions (assumed 5% annual)
        4. Ecosystem grants
        """
        vesting = self.calculate_vesting_schedule()
        months = np.arange(self.config.MONTHS)

        # Start with initial circulating supply
        circulating = np.full(self.config.MONTHS, self.config.INITIAL_CIRCULATING)

        # Add vesting unlocks
        circulating += vesting['cumulative_unlock'].values

        # DAO treasury emissions (conservative 5% annual release)
        # This funds ecosystem development, grants, and incentives
        dao_annual_emission_rate = 0.05
        dao_monthly_emission = self.config.DAO_TREASURY * dao_annual_emission_rate / 12
        dao_cumulative = np.minimum(
            months * dao_monthly_emission,
            self.config.DAO_TREASURY * 0.5  # Cap at 50% of treasury over 10 years
        )
        circulating += dao_cumulative

        # Cap at max supply
        circulating = np.minimum(circulating, self.config.INITIAL_SUPPLY)

        return pd.DataFrame({
            'month': months,
            'year': months / 12,
            'circulating_supply': circulating,
            'pct_of_max': circulating / self.config.INITIAL_SUPPLY * 100
        })


# =============================================================================
# VALUE ACCRUAL MODEL
# =============================================================================

class ValueAccrualModel:
    """
    Models value accrual mechanisms for ARB token holders.

    Key revenue streams:
    1. Sequencer revenue - Transaction fees captured by Arbitrum sequencer
    2. Timeboost MEV - MEV capture through priority ordering
    3. Orbit chain fees - Fees from L3 chains built on Arbitrum
    """

    def __init__(self, config: TokenomicsConfig):
        self.config = config

    def project_sequencer_revenue(self, growth_rates: np.ndarray) -> np.ndarray:
        """
        Project sequencer revenue over time.

        Assumptions:
        - Base: $25M annual starting revenue
        - Growth driven by transaction volume and L2 adoption
        - Margins improve with scale (fixed costs amortized)

        Args:
            growth_rates: Array of monthly growth rates

        Returns:
            Array of monthly sequencer revenue
        """
        monthly_base = self.config.SEQUENCER_ANNUAL_REVENUE / 12
        revenue = np.zeros(self.config.MONTHS)
        revenue[0] = monthly_base

        for i in range(1, self.config.MONTHS):
            revenue[i] = revenue[i-1] * (1 + growth_rates[i])

        return revenue

    def project_timeboost_revenue(self, sequencer_revenue: np.ndarray) -> np.ndarray:
        """
        Project Timeboost MEV capture revenue.

        Timeboost is Arbitrum's MEV auction mechanism where searchers
        bid for priority transaction ordering.

        Assumptions:
        - Initial capture: 10% of sequencer revenue
        - Grows to 30% as MEV infrastructure matures
        - Ramp-up over 24 months
        """
        months = np.arange(self.config.MONTHS)

        # Timeboost capture ratio (10% -> 30% over 24 months)
        initial_ratio = 0.10
        mature_ratio = 0.30
        ramp_months = 24

        ratio = np.minimum(
            initial_ratio + (mature_ratio - initial_ratio) * months / ramp_months,
            mature_ratio
        )

        return sequencer_revenue * ratio

    def project_orbit_fees(self, ecosystem_multiplier: np.ndarray) -> np.ndarray:
        """
        Project fees from Orbit L3 chains.

        Orbit chains pay licensing/security fees to Arbitrum.
        Revenue scales with number and size of Orbit deployments.

        Assumptions:
        - Initial: $1M annual (early stage)
        - Growth tied to ecosystem adoption multiplier
        - Potential for exponential growth with successful L3s
        """
        base_annual = 1_000_000  # $1M annual starting
        base_monthly = base_annual / 12

        return base_monthly * ecosystem_multiplier

    def calculate_total_revenue(self, scenario: str = 'base') -> pd.DataFrame:
        """
        Calculate total protocol revenue under different scenarios.

        Args:
            scenario: 'bull', 'base', or 'bear'

        Returns:
            DataFrame with monthly revenue breakdown
        """
        months = np.arange(self.config.MONTHS)

        # Growth parameters by scenario
        if scenario == 'bull':
            # High L2 adoption, DeFi summer 2.0, regulatory clarity
            seq_growth_monthly = 0.03  # 3% monthly = ~43% annual
            seq_vol = 0.02
            eco_multiplier_end = 50
        elif scenario == 'bear':
            # Competition from other L2s, regulatory headwinds
            seq_growth_monthly = 0.005  # 0.5% monthly = ~6% annual
            seq_vol = 0.03
            eco_multiplier_end = 5
        else:  # base
            # Moderate growth, steady adoption
            seq_growth_monthly = 0.015  # 1.5% monthly = ~20% annual
            seq_vol = 0.025
            eco_multiplier_end = 20

        # Generate growth rates with volatility
        growth_rates = np.random.normal(seq_growth_monthly, seq_vol, self.config.MONTHS)

        # Ecosystem multiplier (1 -> end value over time)
        eco_multiplier = 1 + (eco_multiplier_end - 1) * (months / self.config.MONTHS) ** 1.5

        # Calculate revenue streams
        seq_revenue = self.project_sequencer_revenue(growth_rates)
        timeboost = self.project_timeboost_revenue(seq_revenue)
        orbit_fees = self.project_orbit_fees(eco_multiplier)

        total_revenue = seq_revenue + timeboost + orbit_fees

        return pd.DataFrame({
            'month': months,
            'year': months / 12,
            'sequencer_revenue': seq_revenue,
            'timeboost_revenue': timeboost,
            'orbit_fees': orbit_fees,
            'total_revenue': total_revenue,
            'annual_revenue': total_revenue * 12  # Annualized
        })


# =============================================================================
# DEMAND MODEL
# =============================================================================

class DemandModel:
    """
    Models demand drivers for ARB token.

    Key demand factors:
    1. Governance participation - Voting on proposals
    2. Staking/delegation - Future staking mechanisms
    3. Ecosystem growth - Network effects and adoption
    """

    def __init__(self, config: TokenomicsConfig):
        self.config = config

    def calculate_governance_demand(self, scenario: str = 'base') -> np.ndarray:
        """
        Model governance participation rate over time.

        Governance creates demand as tokens are locked for voting.
        Higher participation = lower effective circulating supply.

        Returns:
            Array of governance participation rates (0-1)
        """
        months = np.arange(self.config.MONTHS)

        # Participation parameters by scenario
        if scenario == 'bull':
            initial_rate = 0.10
            mature_rate = 0.40
        elif scenario == 'bear':
            initial_rate = 0.05
            mature_rate = 0.15
        else:  # base
            initial_rate = 0.08
            mature_rate = 0.25

        # S-curve adoption of governance participation
        midpoint = 36  # 3 years to reach midpoint
        steepness = 0.1

        participation = initial_rate + (mature_rate - initial_rate) / (
            1 + np.exp(-steepness * (months - midpoint))
        )

        return participation

    def calculate_staking_demand(self, scenario: str = 'base') -> np.ndarray:
        """
        Model staking/delegation demand.

        Future staking mechanism will create demand for yield.
        Assumes staking launches in month 12 and ramps up.

        Returns:
            Array of staking rates (0-1)
        """
        months = np.arange(self.config.MONTHS)
        staking = np.zeros(self.config.MONTHS)

        # Staking parameters by scenario
        if scenario == 'bull':
            max_stake_rate = 0.50
            ramp_months = 24
        elif scenario == 'bear':
            max_stake_rate = 0.20
            ramp_months = 48
        else:  # base
            max_stake_rate = 0.35
            ramp_months = 36

        # Staking launches month 12
        staking_start = 12

        for i in range(staking_start, self.config.MONTHS):
            months_since_launch = i - staking_start
            staking[i] = max_stake_rate * (1 - np.exp(-months_since_launch / ramp_months * 3))

        return staking

    def calculate_ecosystem_multiplier(self, scenario: str = 'base') -> np.ndarray:
        """
        Calculate ecosystem growth multiplier.

        Reflects network effects:
        - Number of dApps
        - TVL growth
        - User growth
        - Developer activity

        Returns:
            Array of ecosystem multipliers (1 = current state)
        """
        months = np.arange(self.config.MONTHS)

        # Growth parameters by scenario
        if scenario == 'bull':
            annual_growth = 0.50  # 50% annual ecosystem growth
        elif scenario == 'bear':
            annual_growth = 0.10  # 10% annual
        else:  # base
            annual_growth = 0.25  # 25% annual

        monthly_growth = (1 + annual_growth) ** (1/12) - 1
        multiplier = (1 + monthly_growth) ** months

        return multiplier

    def calculate_demand_metrics(self, scenario: str = 'base') -> pd.DataFrame:
        """
        Calculate all demand metrics.

        Returns:
            DataFrame with demand metrics over time
        """
        months = np.arange(self.config.MONTHS)

        governance = self.calculate_governance_demand(scenario)
        staking = self.calculate_staking_demand(scenario)
        ecosystem = self.calculate_ecosystem_multiplier(scenario)

        # Effective demand multiplier combines all factors
        # Higher participation + staking reduces effective supply
        # Ecosystem growth drives new demand
        demand_multiplier = ecosystem * (1 + governance + staking)

        return pd.DataFrame({
            'month': months,
            'year': months / 12,
            'governance_participation': governance,
            'staking_rate': staking,
            'ecosystem_multiplier': ecosystem,
            'total_demand_multiplier': demand_multiplier
        })


# =============================================================================
# PRICE MODEL
# =============================================================================

class PriceModel:
    """
    Models ARB token price dynamics based on supply, demand, and revenue.

    Valuation approaches:
    1. Market cap to revenue (like P/S ratio)
    2. Fully diluted valuation analysis
    3. Supply-demand equilibrium
    """

    def __init__(self, tokenomics_config: TokenomicsConfig, market_config: MarketConfig):
        self.t_config = tokenomics_config
        self.m_config = market_config

    def calculate_base_price(
        self,
        circulating_supply: np.ndarray,
        revenue: np.ndarray,
        demand_multiplier: np.ndarray,
        scenario: str = 'base'
    ) -> np.ndarray:
        """
        Calculate base price trajectory without Monte Carlo noise.

        Methodology:
        1. Estimate market cap using revenue multiple
        2. Adjust for demand multiplier
        3. Divide by circulating supply

        Args:
            circulating_supply: Array of circulating supply
            revenue: Array of annual revenue
            demand_multiplier: Array of demand multipliers
            scenario: 'bull', 'base', or 'bear'

        Returns:
            Array of prices
        """
        # Revenue multiple (like P/S ratio for crypto)
        # Crypto protocols typically trade at high multiples due to growth
        if scenario == 'bull':
            base_multiple = 50
            growth_premium = 1.5
        elif scenario == 'bear':
            base_multiple = 20
            growth_premium = 0.8
        else:  # base
            base_multiple = 35
            growth_premium = 1.0

        # Revenue multiple expands/contracts with ecosystem growth
        months = np.arange(len(revenue))
        multiple = base_multiple * (demand_multiplier / demand_multiplier[0]) ** 0.3

        # Market cap = Revenue * Multiple
        market_cap = revenue * multiple * growth_premium

        # Price = Market Cap / Circulating Supply
        price = market_cap / circulating_supply

        # Smooth initial transition from current price
        initial_weight = np.exp(-months / 12)
        price = initial_weight * self.m_config.CURRENT_PRICE + (1 - initial_weight) * price

        return price

    def add_volatility(
        self,
        base_price: np.ndarray,
        scenario: str = 'base'
    ) -> np.ndarray:
        """
        Add realistic volatility to price series.

        Uses geometric Brownian motion with mean reversion
        to simulate crypto price dynamics.

        Args:
            base_price: Base price trajectory
            scenario: 'bull', 'base', or 'bear'

        Returns:
            Price series with volatility
        """
        n_months = len(base_price)

        # Volatility parameters
        if scenario == 'bull':
            vol = self.m_config.BULL_VOLATILITY
        elif scenario == 'bear':
            vol = self.m_config.BEAR_VOLATILITY
        else:
            vol = self.m_config.BASE_VOLATILITY

        monthly_vol = vol / np.sqrt(12)

        # Generate random shocks
        shocks = np.random.normal(0, monthly_vol, n_months)

        # Mean reversion strength (price tends to revert to fundamentals)
        mean_reversion = 0.1

        # Price with volatility
        price = np.zeros(n_months)
        price[0] = base_price[0]

        for i in range(1, n_months):
            # Log price change with mean reversion
            log_diff = (np.log(base_price[i]) - np.log(price[i-1])) * mean_reversion
            price[i] = price[i-1] * np.exp(log_diff + shocks[i])

        return price


# =============================================================================
# MONTE CARLO SIMULATION
# =============================================================================

class MonteCarloSimulator:
    """
    Runs Monte Carlo simulations to generate price distributions
    and confidence intervals.
    """

    def __init__(self, tokenomics_config: TokenomicsConfig, market_config: MarketConfig):
        self.t_config = tokenomics_config
        self.m_config = market_config

        # Initialize component models
        self.supply_model = TokenSupplyModel(tokenomics_config)
        self.revenue_model = ValueAccrualModel(tokenomics_config)
        self.demand_model = DemandModel(tokenomics_config)
        self.price_model = PriceModel(tokenomics_config, market_config)

    def run_simulation(self, n_simulations: int = 1000) -> Dict[str, np.ndarray]:
        """
        Run Monte Carlo simulation across all scenarios.

        Args:
            n_simulations: Number of simulation runs

        Returns:
            Dictionary with simulation results
        """
        months = self.t_config.MONTHS

        # Get supply (deterministic)
        supply_df = self.supply_model.calculate_circulating_supply()
        circulating = supply_df['circulating_supply'].values

        # Storage for simulations
        results = {
            'bull': np.zeros((n_simulations, months)),
            'base': np.zeros((n_simulations, months)),
            'bear': np.zeros((n_simulations, months))
        }

        for scenario in ['bull', 'base', 'bear']:
            for sim in range(n_simulations):
                # Generate revenue (stochastic)
                revenue_df = self.revenue_model.calculate_total_revenue(scenario)
                revenue = revenue_df['annual_revenue'].values

                # Generate demand (deterministic base with scenario)
                demand_df = self.demand_model.calculate_demand_metrics(scenario)
                demand_mult = demand_df['total_demand_multiplier'].values

                # Calculate base price
                base_price = self.price_model.calculate_base_price(
                    circulating, revenue, demand_mult, scenario
                )

                # Add volatility
                price = self.price_model.add_volatility(base_price, scenario)

                results[scenario][sim] = price

        return results

    def calculate_statistics(
        self,
        simulations: Dict[str, np.ndarray]
    ) -> Dict[str, pd.DataFrame]:
        """
        Calculate statistical metrics from simulations.

        Returns:
            Dictionary with statistics DataFrames
        """
        stats = {}

        for scenario, prices in simulations.items():
            months = np.arange(prices.shape[1])

            # Calculate percentiles
            p5 = np.percentile(prices, 5, axis=0)
            p25 = np.percentile(prices, 25, axis=0)
            p50 = np.percentile(prices, 50, axis=0)
            p75 = np.percentile(prices, 75, axis=0)
            p95 = np.percentile(prices, 95, axis=0)

            mean = np.mean(prices, axis=0)
            std = np.std(prices, axis=0)

            stats[scenario] = pd.DataFrame({
                'month': months,
                'year': months / 12,
                'mean': mean,
                'median': p50,
                'std': std,
                'p5': p5,
                'p25': p25,
                'p75': p75,
                'p95': p95
            })

        return stats


# =============================================================================
# RISK METRICS
# =============================================================================

class RiskMetrics:
    """
    Calculates key risk and return metrics.
    """

    def __init__(self, market_config: MarketConfig):
        self.m_config = market_config

    def calculate_var(
        self,
        simulations: np.ndarray,
        confidence: float = 0.95,
        horizon_months: int = 12
    ) -> float:
        """
        Calculate Value at Risk.

        Args:
            simulations: Array of price simulations
            confidence: Confidence level (e.g., 0.95 for 95%)
            horizon_months: Time horizon in months

        Returns:
            VaR as percentage loss
        """
        # Get returns over horizon
        initial_prices = simulations[:, 0]
        final_prices = simulations[:, horizon_months]
        returns = (final_prices - initial_prices) / initial_prices

        # VaR is the negative of the (1-confidence) percentile
        var = -np.percentile(returns, (1 - confidence) * 100)

        return var

    def calculate_expected_return(
        self,
        simulations: np.ndarray,
        horizon_months: int = 12
    ) -> float:
        """
        Calculate expected return.

        Args:
            simulations: Array of price simulations
            horizon_months: Time horizon in months

        Returns:
            Expected return as percentage
        """
        initial_prices = simulations[:, 0]
        final_prices = simulations[:, horizon_months]
        returns = (final_prices - initial_prices) / initial_prices

        return np.mean(returns)

    def calculate_sharpe_ratio(
        self,
        simulations: np.ndarray,
        horizon_months: int = 12
    ) -> float:
        """
        Calculate Sharpe Ratio equivalent.

        Args:
            simulations: Array of price simulations
            horizon_months: Time horizon in months

        Returns:
            Sharpe ratio
        """
        initial_prices = simulations[:, 0]
        final_prices = simulations[:, horizon_months]
        returns = (final_prices - initial_prices) / initial_prices

        # Annualize returns and volatility
        annual_factor = 12 / horizon_months
        annual_return = np.mean(returns) * annual_factor
        annual_vol = np.std(returns) * np.sqrt(annual_factor)

        # Sharpe ratio
        sharpe = (annual_return - self.m_config.RISK_FREE_RATE) / annual_vol

        return sharpe

    def calculate_max_drawdown(self, price_series: np.ndarray) -> float:
        """
        Calculate maximum drawdown.

        Args:
            price_series: Array of prices

        Returns:
            Maximum drawdown as percentage
        """
        peak = np.maximum.accumulate(price_series)
        drawdown = (peak - price_series) / peak

        return np.max(drawdown)


# =============================================================================
# VISUALIZATION
# =============================================================================

class Visualizer:
    """
    Creates visualizations for the ARB token model.
    """

    def __init__(self, output_dir: str = '/home/user/BITG/models/'):
        self.output_dir = output_dir
        plt.style.use('seaborn-v0_8-whitegrid')

    def plot_supply_curve(self, supply_df: pd.DataFrame):
        """Plot token supply over time."""
        fig, ax = plt.subplots(figsize=(12, 6))

        ax.plot(
            supply_df['year'],
            supply_df['circulating_supply'] / 1e9,
            linewidth=2,
            color='#3B82F6'
        )

        ax.axhline(
            y=10, color='#EF4444', linestyle='--',
            label='Max Supply (10B)', linewidth=1
        )

        ax.set_xlabel('Year', fontsize=12)
        ax.set_ylabel('Circulating Supply (Billions)', fontsize=12)
        ax.set_title('ARB Token Supply Projection', fontsize=14, fontweight='bold')
        ax.legend()
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 11)

        plt.tight_layout()
        plt.savefig(f'{self.output_dir}supply_curve.png', dpi=150)
        plt.close()

    def plot_revenue_projection(self, revenue_dfs: Dict[str, pd.DataFrame]):
        """Plot revenue projections by scenario."""
        fig, ax = plt.subplots(figsize=(12, 6))

        colors = {'bull': '#10B981', 'base': '#3B82F6', 'bear': '#EF4444'}
        labels = {'bull': 'Bull Case', 'base': 'Base Case', 'bear': 'Bear Case'}

        for scenario, df in revenue_dfs.items():
            ax.plot(
                df['year'],
                df['annual_revenue'] / 1e6,
                linewidth=2,
                color=colors[scenario],
                label=labels[scenario]
            )

        ax.set_xlabel('Year', fontsize=12)
        ax.set_ylabel('Annual Revenue ($M)', fontsize=12)
        ax.set_title('Protocol Revenue Projections', fontsize=14, fontweight='bold')
        ax.legend()
        ax.set_xlim(0, 10)

        plt.tight_layout()
        plt.savefig(f'{self.output_dir}revenue_projection.png', dpi=150)
        plt.close()

    def plot_price_scenarios(self, stats: Dict[str, pd.DataFrame]):
        """Plot price scenarios with confidence intervals."""
        fig, axes = plt.subplots(1, 3, figsize=(15, 5))

        colors = {'bull': '#10B981', 'base': '#3B82F6', 'bear': '#EF4444'}
        titles = {
            'bull': 'Bull Case',
            'base': 'Base Case',
            'bear': 'Bear Case'
        }

        for ax, scenario in zip(axes, ['bull', 'base', 'bear']):
            df = stats[scenario]

            # Plot confidence intervals
            ax.fill_between(
                df['year'], df['p5'], df['p95'],
                alpha=0.2, color=colors[scenario],
                label='5th-95th percentile'
            )
            ax.fill_between(
                df['year'], df['p25'], df['p75'],
                alpha=0.3, color=colors[scenario],
                label='25th-75th percentile'
            )
            ax.plot(
                df['year'], df['median'],
                linewidth=2, color=colors[scenario],
                label='Median'
            )

            ax.set_xlabel('Year', fontsize=11)
            ax.set_ylabel('Price (USD)', fontsize=11)
            ax.set_title(titles[scenario], fontsize=12, fontweight='bold')
            ax.legend(fontsize=8)
            ax.set_xlim(0, 10)
            ax.set_ylim(bottom=0)

        plt.suptitle('ARB Price Scenarios with Confidence Intervals',
                    fontsize=14, fontweight='bold', y=1.02)
        plt.tight_layout()
        plt.savefig(f'{self.output_dir}price_scenarios.png', dpi=150)
        plt.close()

    def plot_monte_carlo_distribution(
        self,
        simulations: Dict[str, np.ndarray],
        horizon_months: int = 60
    ):
        """Plot distribution of final prices from Monte Carlo."""
        fig, axes = plt.subplots(1, 3, figsize=(15, 5))

        colors = {'bull': '#10B981', 'base': '#3B82F6', 'bear': '#EF4444'}
        titles = {
            'bull': f'Bull Case ({horizon_months//12}Y)',
            'base': f'Base Case ({horizon_months//12}Y)',
            'bear': f'Bear Case ({horizon_months//12}Y)'
        }

        for ax, scenario in zip(axes, ['bull', 'base', 'bear']):
            prices = simulations[scenario][:, horizon_months]

            ax.hist(
                prices, bins=50, color=colors[scenario],
                alpha=0.7, edgecolor='white'
            )

            # Add statistics lines
            median = np.median(prices)
            mean = np.mean(prices)

            ax.axvline(median, color='black', linestyle='-',
                      linewidth=2, label=f'Median: ${median:.2f}')
            ax.axvline(mean, color='black', linestyle='--',
                      linewidth=2, label=f'Mean: ${mean:.2f}')

            ax.set_xlabel('Price (USD)', fontsize=11)
            ax.set_ylabel('Frequency', fontsize=11)
            ax.set_title(titles[scenario], fontsize=12, fontweight='bold')
            ax.legend(fontsize=8)

        plt.suptitle('Monte Carlo Price Distribution',
                    fontsize=14, fontweight='bold', y=1.02)
        plt.tight_layout()
        plt.savefig(f'{self.output_dir}monte_carlo_distribution.png', dpi=150)
        plt.close()

    def plot_combined_scenarios(self, stats: Dict[str, pd.DataFrame]):
        """Plot all scenarios on single chart."""
        fig, ax = plt.subplots(figsize=(12, 7))

        colors = {'bull': '#10B981', 'base': '#3B82F6', 'bear': '#EF4444'}
        labels = {'bull': 'Bull Case', 'base': 'Base Case', 'bear': 'Bear Case'}

        for scenario in ['bull', 'base', 'bear']:
            df = stats[scenario]

            # Plot confidence interval (shaded)
            ax.fill_between(
                df['year'], df['p25'], df['p75'],
                alpha=0.15, color=colors[scenario]
            )

            # Plot median line
            ax.plot(
                df['year'], df['median'],
                linewidth=2.5, color=colors[scenario],
                label=f"{labels[scenario]} (Median)"
            )

        ax.set_xlabel('Year', fontsize=12)
        ax.set_ylabel('Price (USD)', fontsize=12)
        ax.set_title('ARB Token Price Projections - All Scenarios',
                    fontsize=14, fontweight='bold')
        ax.legend(loc='upper left', fontsize=10)
        ax.set_xlim(0, 10)
        ax.set_ylim(bottom=0)

        # Add grid
        ax.grid(True, alpha=0.3)

        plt.tight_layout()
        plt.savefig(f'{self.output_dir}combined_scenarios.png', dpi=150)
        plt.close()


# =============================================================================
# MAIN EXECUTION
# =============================================================================

def main():
    """
    Main execution function for ARB token model.
    """
    print("=" * 60)
    print("ARB TOKEN ECONOMIC MODEL")
    print("=" * 60)
    print()

    # Initialize configurations
    t_config = TokenomicsConfig()
    m_config = MarketConfig()

    # Initialize models
    supply_model = TokenSupplyModel(t_config)
    revenue_model = ValueAccrualModel(t_config)
    demand_model = DemandModel(t_config)
    simulator = MonteCarloSimulator(t_config, m_config)
    risk_metrics = RiskMetrics(m_config)
    visualizer = Visualizer()

    # =========================================================================
    # SUPPLY ANALYSIS
    # =========================================================================
    print("1. TOKEN SUPPLY ANALYSIS")
    print("-" * 40)

    supply_df = supply_model.calculate_circulating_supply()

    print(f"Initial Circulating Supply: {t_config.INITIAL_CIRCULATING/1e9:.2f}B ARB")
    print(f"Year 5 Circulating Supply:  {supply_df.iloc[60]['circulating_supply']/1e9:.2f}B ARB")
    print(f"Year 10 Circulating Supply: {supply_df.iloc[-1]['circulating_supply']/1e9:.2f}B ARB")
    print(f"Final % of Max Supply:      {supply_df.iloc[-1]['pct_of_max']:.1f}%")
    print()

    # =========================================================================
    # REVENUE PROJECTIONS
    # =========================================================================
    print("2. REVENUE PROJECTIONS")
    print("-" * 40)

    revenue_dfs = {}
    for scenario in ['bull', 'base', 'bear']:
        revenue_dfs[scenario] = revenue_model.calculate_total_revenue(scenario)

    print("Annual Revenue at Year 5:")
    for scenario in ['bull', 'base', 'bear']:
        rev = revenue_dfs[scenario].iloc[60]['annual_revenue']
        print(f"  {scenario.capitalize():6s}: ${rev/1e6:>8.1f}M")

    print("\nAnnual Revenue at Year 10:")
    for scenario in ['bull', 'base', 'bear']:
        rev = revenue_dfs[scenario].iloc[-1]['annual_revenue']
        print(f"  {scenario.capitalize():6s}: ${rev/1e6:>8.1f}M")
    print()

    # =========================================================================
    # MONTE CARLO SIMULATION
    # =========================================================================
    print("3. MONTE CARLO SIMULATION")
    print("-" * 40)
    print(f"Running {t_config.N_SIMULATIONS} simulations...")

    simulations = simulator.run_simulation(t_config.N_SIMULATIONS)
    stats = simulator.calculate_statistics(simulations)

    print("Done!\n")

    # =========================================================================
    # PRICE PROJECTIONS
    # =========================================================================
    print("4. PRICE PROJECTIONS")
    print("-" * 40)

    print("Median Price at Year 5:")
    for scenario in ['bull', 'base', 'bear']:
        price = stats[scenario].iloc[60]['median']
        print(f"  {scenario.capitalize():6s}: ${price:>7.2f}")

    print("\nMedian Price at Year 10:")
    for scenario in ['bull', 'base', 'bear']:
        price = stats[scenario].iloc[-1]['median']
        print(f"  {scenario.capitalize():6s}: ${price:>7.2f}")

    print("\n95% Confidence Interval at Year 5 (Base Case):")
    base_5y = stats['base'].iloc[60]
    print(f"  5th percentile:  ${base_5y['p5']:.2f}")
    print(f"  95th percentile: ${base_5y['p95']:.2f}")
    print()

    # =========================================================================
    # RISK METRICS
    # =========================================================================
    print("5. RISK METRICS")
    print("-" * 40)

    for scenario in ['bull', 'base', 'bear']:
        sims = simulations[scenario]

        var_1y = risk_metrics.calculate_var(sims, 0.95, 12)
        expected_return_1y = risk_metrics.calculate_expected_return(sims, 12)
        sharpe_1y = risk_metrics.calculate_sharpe_ratio(sims, 12)

        print(f"\n{scenario.capitalize()} Case (1-Year Horizon):")
        print(f"  Expected Return:     {expected_return_1y*100:>7.1f}%")
        print(f"  95% VaR:             {var_1y*100:>7.1f}%")
        print(f"  Sharpe Ratio:        {sharpe_1y:>7.2f}")

    # 5-year metrics for base case
    print("\nBase Case (5-Year Horizon):")
    sims = simulations['base']
    expected_return_5y = risk_metrics.calculate_expected_return(sims, 60)
    var_5y = risk_metrics.calculate_var(sims, 0.95, 60)
    sharpe_5y = risk_metrics.calculate_sharpe_ratio(sims, 60)

    print(f"  Expected Return:     {expected_return_5y*100:>7.1f}%")
    print(f"  95% VaR:             {var_5y*100:>7.1f}%")
    print(f"  Sharpe Ratio:        {sharpe_5y:>7.2f}")
    print()

    # =========================================================================
    # GENERATE VISUALIZATIONS
    # =========================================================================
    print("6. GENERATING VISUALIZATIONS")
    print("-" * 40)

    visualizer.plot_supply_curve(supply_df)
    print("  - supply_curve.png")

    visualizer.plot_revenue_projection(revenue_dfs)
    print("  - revenue_projection.png")

    visualizer.plot_price_scenarios(stats)
    print("  - price_scenarios.png")

    visualizer.plot_monte_carlo_distribution(simulations, 60)
    print("  - monte_carlo_distribution.png")

    visualizer.plot_combined_scenarios(stats)
    print("  - combined_scenarios.png")

    print("\nVisualizations saved to /home/user/BITG/models/")
    print()

    # =========================================================================
    # SUMMARY
    # =========================================================================
    print("=" * 60)
    print("MODEL SUMMARY")
    print("=" * 60)

    # Expected value calculation (probability-weighted)
    # Assume: 20% bull, 50% base, 30% bear
    weights = {'bull': 0.20, 'base': 0.50, 'bear': 0.30}

    ev_5y = sum(
        weights[s] * stats[s].iloc[60]['median']
        for s in ['bull', 'base', 'bear']
    )

    ev_10y = sum(
        weights[s] * stats[s].iloc[-1]['median']
        for s in ['bull', 'base', 'bear']
    )

    print(f"\nProbability-Weighted Expected Values:")
    print(f"  (20% Bull, 50% Base, 30% Bear)")
    print(f"  Year 5:  ${ev_5y:.2f}")
    print(f"  Year 10: ${ev_10y:.2f}")

    # Return multiples
    print(f"\nReturn Multiples (from ${m_config.CURRENT_PRICE:.2f}):")
    print(f"  Year 5:  {ev_5y/m_config.CURRENT_PRICE:.1f}x")
    print(f"  Year 10: {ev_10y/m_config.CURRENT_PRICE:.1f}x")

    print("\n" + "=" * 60)
    print("Model execution complete!")
    print("=" * 60)

    return {
        'supply': supply_df,
        'revenue': revenue_dfs,
        'simulations': simulations,
        'stats': stats
    }


if __name__ == "__main__":
    results = main()
