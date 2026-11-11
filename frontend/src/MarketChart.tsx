import { useEffect, useRef, useState } from 'react';
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries,
  LineStyle, createChart,
  type IChartApi, type ISeriesApi, type Time, type UTCTimestamp,
} from 'lightweight-charts';
import type { Bar, History } from './types';
import { chartTheme } from './chartTheme';

type Props = {
  history: History; mode: 'candles' | 'line'; sma20: boolean; sma50: boolean;
  ema20: boolean; oscillator: 'rsi' | 'macd' | 'none';
};
const asTime = (time: number) => time as UTCTimestamp;
const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dateLabel = (value: Time, intraday: boolean) => {
  if (typeof value !== 'number') return String(value);
  return new Date(value * 1000).toLocaleString('en-US', {
    timeZone: 'America/New_York', month: 'short', day: 'numeric',
    ...(intraday ? { hour: '2-digit', minute: '2-digit', hour12: false } : {}),
  });
};

export function MarketChart(props: Props) {
  const container = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const keyRef = useRef('');
  const [hover, setHover] = useState<Bar | null>(null);
  const { history, mode, sma20, sma50, ema20, oscillator } = props;
  useEffect(() => {
    if (!container.current || !history.bars.length) return;
    setHover(null);
    const intraday = history.timeframe !== '1Day';
    const barsByTime = new Map(history.bars.map(b => [b.time, b]));
    // Preserve the user's pan/zoom across background refreshes for the same view.
    const key = `${history.symbol}:${history.range}:${mode}:${sma20}:${sma50}:${ema20}:${oscillator}`;
    const visible = keyRef.current === key ? chartRef.current?.timeScale().getVisibleLogicalRange() : null;
    chartRef.current?.remove();
    const chart = createChart(container.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: chartTheme.background }, textColor: chartTheme.text,
        fontFamily: "'Inter', 'Segoe UI', sans-serif", fontSize: 11, attributionLogo: true,
        panes: { separatorColor: chartTheme.separator, separatorHoverColor: chartTheme.separatorHover, enableResize: true } },
      grid: { vertLines: { color: chartTheme.grid }, horzLines: { color: chartTheme.grid, style: LineStyle.Dotted } },
      rightPriceScale: { borderVisible: false, minimumWidth: 65 },
      timeScale: { borderVisible: false, timeVisible: intraday, secondsVisible: false,
        rightOffset: 3, tickMarkFormatter: (time: Time) => dateLabel(time, intraday) },
      localization: { timeFormatter: (time: Time) => dateLabel(time, intraday) },
      crosshair: { mode: CrosshairMode.Normal,
        vertLine: { color: chartTheme.crosshair, labelBackgroundColor: chartTheme.crosshairLabel },
        horzLine: { color: chartTheme.crosshair, labelBackgroundColor: chartTheme.crosshairLabel } },
    });
    chartRef.current = chart;
    keyRef.current = key;
    if (mode === 'candles') {
      const candles = chart.addSeries(CandlestickSeries, {
        upColor: chartTheme.up, downColor: chartTheme.down, borderVisible: false,
        wickUpColor: chartTheme.up, wickDownColor: chartTheme.down, priceLineColor: chartTheme.up,
      });
      candles.setData(history.bars.map(b => ({ ...b, time: asTime(b.time) })));
    } else {
      const line = chart.addSeries(LineSeries, { color: chartTheme.up, lineWidth: 2, crosshairMarkerRadius: 4 });
      line.setData(history.bars.map(b => ({ time: asTime(b.time), value: b.close })));
    }
    const addLine = (field: 'sma20' | 'sma50' | 'ema20' | 'rsi' | 'macd' | 'signal', color: string, pane = 0) => {
      const series = chart.addSeries(LineSeries, {
        color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
        crosshairMarkerVisible: false, priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
      }, pane);
      series.setData(history.bars.flatMap(b => b[field] == null ? [] : [{ time: asTime(b.time), value: b[field]! }]));
      return series;
    };
    if (sma20) addLine('sma20', chartTheme.gold);
    if (sma50) addLine('sma50', chartTheme.purple);
    if (ema20) addLine('ema20', chartTheme.blue);
    const volume = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false,
    }, 1);
    volume.setData(history.bars.map(b => ({ time: asTime(b.time), value: b.volume,
      color: b.close >= b.open ? '#34835470' : '#c8555070' })));
    if (oscillator === 'rsi') {
      const line = addLine('rsi', chartTheme.purple, 2);
      line.applyOptions({ autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) });
      [30, 70].forEach(price => line.createPriceLine({ price, color: chartTheme.crosshair, lineWidth: 1,
        lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: '' }));
    } else if (oscillator === 'macd') {
      addLine('macd', chartTheme.purple, 2);
      addLine('signal', chartTheme.gold, 2);
      const histogram: ISeriesApi<'Histogram'> = chart.addSeries(HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false,
      }, 2);
      histogram.setData(history.bars.flatMap(b => b.histogram == null ? [] : [{
        time: asTime(b.time), value: b.histogram, color: b.histogram >= 0 ? '#34835490' : '#c8555090',
      }]));
    }
    chart.panes()[0].setStretchFactor(5);
    chart.panes()[1].setStretchFactor(1);
    if (oscillator !== 'none') chart.panes()[2].setStretchFactor(1.6);
    chart.subscribeCrosshairMove(param => {
      setHover(typeof param.time === 'number' ? barsByTime.get(param.time) ?? null : null);
    });
    if (visible) chart.timeScale().setVisibleLogicalRange(visible);
    else chart.timeScale().fitContent();
    // Cleanup happens at the start of the next render to capture the old viewport first.
  }, [history, mode, sma20, sma50, ema20, oscillator]);
  useEffect(() => () => { chartRef.current?.remove(); chartRef.current = null; }, []);
  const active = hover ?? history.bars[history.bars.length - 1];
  return <div className="chart-wrap">
    <div className="ohlc" aria-live="off">
      <span className="ohlc-time">{active ? dateLabel(asTime(active.time), history.timeframe !== '1Day') : '—'}</span>
      {active && <><span>O <b>{money(active.open)}</b></span><span>H <b>{money(active.high)}</b></span>
        <span>L <b>{money(active.low)}</b></span><span>C <b className={active.close >= active.open ? 'positive' : 'negative'}>{money(active.close)}</b></span></>}
    </div>
    <div className="chart-canvas" ref={container} aria-label={`${history.symbol} price, IEX volume and ${oscillator} chart`} />
    <button className="chart-reset" onClick={() => chartRef.current?.timeScale().fitContent()}>Reset view</button>
    <div className="pane-label volume-label">IEX VOLUME</div>
    {oscillator !== 'none' && <div className="pane-label oscillator-label">{oscillator === 'rsi' ? 'RSI · 14' : 'MACD · 12, 26, 9'}</div>}
  </div>;
}
