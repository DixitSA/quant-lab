from freqtrade.strategy import IStrategy
from pandas import DataFrame


class DonchianBreakout(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = '1h'
    can_short = False
    startup_candle_count = 49
    process_only_new_candles = True
    minimal_roi = {}
    stoploss = -0.10
    use_exit_signal = True

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe['prior_high'] = dataframe['high'].shift(1).rolling(20).max()
        dataframe['prior_low'] = dataframe['low'].shift(1).rolling(10).min()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        breakout = dataframe['close'] > dataframe['prior_high']
        dataframe.loc[breakout & (dataframe['volume'] > 0), 'enter_long'] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        breakdown = dataframe['close'] < dataframe['prior_low']
        dataframe.loc[breakdown & (dataframe['volume'] > 0), 'exit_long'] = 1
        return dataframe
