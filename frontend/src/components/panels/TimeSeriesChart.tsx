import { useMemo, useRef } from 'react';
import Plot from 'react-plotly.js';
import { getToken, ScalarKey } from '../../styles/palette';

interface TimeSeriesChartProps {
  data: Record<string, any>[];
  metrics: string[];
  height?: number;
  showLegend?: boolean;
  xAxisKey?: string;
  theme?: 'dark' | 'ge' | 'schneider';
}

/**
 * Series colours read from the single source of truth (src/styles/palette.ts).
 * Every metric maps to a palette token; `#F97316` flex load is preserved via
 * `assetFlex` (warm family) per PDL §2.4. Metrics without a dedicated asset
 * token fall back to the nearest domain token so no hard-coded hex remains.
 */
const metricToToken: Record<string, ScalarKey> = {
  net_electricity_consumption: 'assetLoad',
  solar_generation: 'assetPv',
  electrical_storage_soc: 'assetBattery',
  battery_power_kw: 'assetBattery',
  ev_charge_kw: 'assetEv',
  flexible_load_kw: 'assetFlex', // #F97316 preserved — warm flex family
  indoor_temperature: 'assetEv', // comfort-adjacent cyan
  cooling_demand: 'assetEv',
  heating_demand: 'assetLoad', // warm
  capacity_factor: 'assetPv',
  available_capacity_kwh: 'assetBattery',
  connected_electric_vehicle_at_charger_soc: 'assetEv',
  departure_time: 'assetEv',
  target_soc: 'assetEv',
  deadline: 'assetGrid',
  status: 'assetGrid',
};

const metricNames: Record<string, string> = {
  net_electricity_consumption: 'Net Load',
  solar_generation: 'PV Gen',
  electrical_storage_soc: 'Battery SOC',
  battery_power_kw: 'Battery Power',
  ev_charge_kw: 'EV Charging',
  flexible_load_kw: 'Flex Load',
  indoor_temperature: 'Indoor Temp',
  cooling_demand: 'Cooling',
  heating_demand: 'Heating',
  capacity_factor: 'Capacity Factor',
  available_capacity_kwh: 'Available Cap',
  connected_electric_vehicle_at_charger_soc: 'EV SOC',
  departure_time: 'Departure',
  target_soc: 'Target SOC',
  deadline: 'Deadline',
  status: 'Status',
};

/** Plotly layout colours that follow the theme (fixes the dark-leak on light). */
function plotlyLayoutColors(theme: 'dark' | 'ge' | 'schneider') {
  const dark = theme === 'dark';
  return {
    font: {
      family: 'IBM Plex Sans, sans-serif',
      color: dark ? '#E8EBF0' : '#212121',
      size: 11,
    },
    xaxis: {
      title: 'Timestep',
      gridcolor: dark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.05)',
      zerolinecolor: dark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)',
      showgrid: true,
      tickfont: { size: 10 },
    },
    yaxis: {
      title: 'Value',
      gridcolor: dark ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.05)',
      zerolinecolor: dark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)',
      showgrid: true,
      tickfont: { size: 10 },
    },
    legend: {
      orientation: 'h',
      y: -0.25,
      x: 0,
      font: { size: 10 },
      bgcolor: dark ? 'rgba(17,24,39,0.8)' : 'rgba(255,255,255,0.8)',
      bordercolor: dark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)',
      borderwidth: 1,
    },
    hoverlabel: {
      bgcolor: dark ? 'rgba(17,24,39,0.95)' : 'rgba(255,255,255,0.95)',
      bordercolor: dark ? 'rgba(255,255,255,0.1)' : 'rgba(0,0,0,0.1)',
      font: { family: 'IBM Plex Sans, sans-serif', size: 11 },
    },
  };
}

export function TimeSeriesChart({
  data,
  metrics,
  height = 200,
  showLegend = true,
  xAxisKey = 'timestep',
  theme = 'dark',
}: TimeSeriesChartProps) {
  const plotRef = useRef<any>(null);

  const layout = useMemo(
    () => ({
      margin: { t: 10, r: 10, b: 40, l: 50 },
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      uirevision: 'true',
      ...plotlyLayoutColors(theme),
      showlegend: showLegend,
      dragmode: 'zoom',
    }),
    [showLegend, theme],
  );

  const traces = useMemo(() => {
    if (!data.length || !metrics.length) return [];

    return metrics.map((metric, index) => {
      const values = data.map((d) => d[metric]);
      const hasValidData = values.some((v) => v !== undefined && v !== null);

      if (!hasValidData) return null;

      const token = metricToToken[metric];
      const color = token ? getToken(theme, token) : `hsl(${(index * 137) % 360}, 70%, 50%)`;

      return {
        x: data.map((d) => d[xAxisKey]),
        y: values,
        name: metricNames[metric] || metric,
        type: 'scatter',
        mode: 'lines',
        line: {
          color,
          width: 2,
          shape: 'spline',
          smoothing: 0.3,
        },
        connectgaps: false,
        hovertemplate: `%{y:.2f}<extra>${metricNames[metric] || metric}</extra>`,
        showlegend: showLegend,
      };
    }).filter(Boolean);
  }, [data, metrics, xAxisKey, showLegend, theme]);

  const config = useMemo(
    () => ({
      displayModeBar: false,
      responsive: true,
      staticPlot: false,
    }),
    [],
  );

  return (
    <div className="w-full" style={{ height }}>
      <Plot
        ref={plotRef}
        data={traces}
        layout={layout}
        config={config}
        useResizeHandler={true}
        className="w-full h-full"
      />
    </div>
  );
}
