from datetime import timedelta
from math import isfinite

from DonchianBreakout import DonchianBreakout
from talib import abstract as ta


class DonchianTrendFilter(DonchianBreakout):
    startup_candle_count = 201

    def populate_indicators(self, dataframe, metadata):
        dataframe = super().populate_indicators(dataframe, metadata)
        dataframe['sma200'] = dataframe['close'].rolling(200).mean()
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe = super().populate_entry_trend(dataframe, metadata)
        dataframe.loc[~(dataframe['close'] > dataframe['sma200']), 'enter_long'] = 0
        return dataframe


class DonchianAtrExit(DonchianBreakout):
    startup_candle_count = 201

    def populate_indicators(self, dataframe, metadata):
        dataframe = super().populate_indicators(dataframe, metadata)
        dataframe['atr14'] = ta.ATR(dataframe, timeperiod=14)
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe

    def custom_exit(self, pair, trade, current_time, **kwargs):
        previous_open = current_time - timedelta(hours=1)
        if previous_open < trade.open_date_utc:
            return None
        frame, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        closed = frame.loc[frame['date'] == previous_open]
        if closed.empty:
            return None
        candle = closed.iloc[-1]
        if not isfinite(candle['atr14']):
            return None
        update = float(candle['high'] - 3 * candle['atr14'])
        ratchet = max(update, trade.get_custom_data('atr_ratchet', default=update))
        trade.set_custom_data('atr_ratchet', ratchet)
        if candle['close'] < ratchet:
            return 'atr14_ratchet'
        return None


class DonchianTimeExit(DonchianBreakout):
    startup_candle_count = 201

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe

    def custom_exit(self, pair, trade, current_time, **kwargs):
        if current_time >= trade.open_date_utc + timedelta(hours=48):
            return 'time_48h'
        return None
