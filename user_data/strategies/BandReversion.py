from freqtrade.strategy import IStrategy
from pandas import DataFrame
from talib import RSI


class BandReversion(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = '1h'
    can_short = False
    startup_candle_count = 49
    process_only_new_candles = True
    minimal_roi = {}
    stoploss = -0.10
    use_exit_signal = True

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        typical_price = (dataframe['high'] + dataframe['low'] + dataframe['close']) / 3
        recent_price = typical_price.rolling(20)
        dataframe['mean'] = recent_price.mean()
        dataframe['lower_band'] = dataframe['mean'] - 2 * recent_price.std(ddof=0)
        dataframe['rsi'] = RSI(dataframe['close'].astype('float64'), timeperiod=14)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        oversold = (dataframe['close'] < dataframe['lower_band']) & (dataframe['rsi'] < 30)
        dataframe.loc[oversold & (dataframe['volume'] > 0), 'enter_long'] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        reverted = dataframe['close'] >= dataframe['mean']
        dataframe.loc[reverted & (dataframe['volume'] > 0), 'exit_long'] = 1
        return dataframe
