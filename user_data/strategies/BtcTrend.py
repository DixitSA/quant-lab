from freqtrade.strategy import IStrategy
from pandas import DataFrame


class BtcTrend(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    startup_candle_count = 49
    process_only_new_candles = True
    minimal_roi = {}
    stoploss = -0.10
    use_exit_signal = True

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["sma24"] = dataframe["close"].rolling(24).mean()
        dataframe["sma48"] = dataframe["close"].rolling(48).mean()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        fast = dataframe["sma24"]
        slow = dataframe["sma48"]
        crossed_up = (fast > slow) & (fast.shift() <= slow.shift())
        dataframe.loc[crossed_up & (dataframe["volume"] > 0), "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        fast = dataframe["sma24"]
        slow = dataframe["sma48"]
        crossed_down = (fast < slow) & (fast.shift() >= slow.shift())
        dataframe.loc[crossed_down & (dataframe["volume"] > 0), "exit_long"] = 1
        return dataframe
