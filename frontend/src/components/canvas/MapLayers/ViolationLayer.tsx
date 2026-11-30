import { ScatterplotLayer } from '@deck.gl/layers';
import { cssVarRgba, DARK, toRgba } from '../../../styles/palette';

interface Violation {
  type: 'voltage' | 'loading';
  element: string;
  elementType: 'bus' | 'line' | 'transformer';
  value: number;
  limit: number;
  severity: 'warning' | 'critical';
  location: { lat: number; lon: number };
  timestamp: number;
}

interface ViolationLayerProps {
  violations: Violation[];
  selectedViolationId: string | null;
  onSelect: (violationId: string) => void;
}

export function createViolationLayer({
  violations,
  selectedViolationId,
  onSelect,
}: ViolationLayerProps) {
  if (violations.length === 0) return null;

  const data = violations.map((v, _index) => ({
    ...v,
    id: `${v.type}-${v.element}-${v.timestamp}`,
    isSelected: `${v.type}-${v.element}-${v.timestamp}` === selectedViolationId,
    coordinates: [v.location.lon, v.location.lat] as [number, number],
  }));

  // Semantic colours from the single source of truth (src/styles/palette.ts),
  // read through CSS custom properties so canvas follows the active theme.
  const severityFill = (severity: 'warning' | 'critical') =>
    severity === 'critical' ? cssVarRgba('sevCritical', 0.86) : cssVarRgba('sevWarning', 0.86);
  const selectedFill = cssVarRgba('sevSelected', 1.0);

  const getFillColor = (d: any): [number, number, number, number] => {
    if (d.isSelected) return selectedFill;
    if (d.severity === 'critical') return severityFill('critical');
    return severityFill('warning');
  };

  const getRadius = (d: any): number => {
    return d.severity === 'critical' ? 20 : 16;
  };

  const pulseLayerCritical = new ScatterplotLayer({
    id: 'violation-pulse-critical',
    data: data.filter((d) => d.severity === 'critical'),
    getPosition: (d) => d.coordinates,
    getRadius: (d) => getRadius(d) + 10 + Math.sin(Date.now() / 200) * 5,
    getFillColor: () => cssVarRgba('sevCritical', 0.59),
    getLineColor: () => cssVarRgba('sevCritical', 0.78),
    getLineWidth: 2,
    lineWidthMinPixels: 2,
    stroked: true,
    filled: false,
    updateTriggers: {
      getRadius: [Date.now()],
    },
  });

  const pulseLayerWarning = new ScatterplotLayer({
    id: 'violation-pulse-warning',
    data: data.filter((d) => d.severity === 'warning'),
    getPosition: (d) => d.coordinates,
    getRadius: (d) => getRadius(d) + 8 + Math.sin(Date.now() / 300) * 4,
    getFillColor: () => cssVarRgba('sevWarning', 0.47),
    getLineColor: () => cssVarRgba('sevWarning', 0.70),
    getLineWidth: 2,
    lineWidthMinPixels: 2,
    stroked: true,
    filled: false,
    updateTriggers: {
      getRadius: [Date.now()],
    },
  });

  const mainLayer = new ScatterplotLayer({
    id: 'violations',
    data,
    getPosition: (d) => d.coordinates,
    getFillColor,
    getRadius,
    radiusMinPixels: 12,
    radiusMaxPixels: 50,
    pickable: true,
    onClick: (info: any) => {
      if (info.object) {
        onSelect(info.object.id);
      }
    },
    updateTriggers: {
      getFillColor: [selectedViolationId],
      getRadius: [selectedViolationId],
    },
  });

  return [pulseLayerCritical, pulseLayerWarning, mainLayer];
}

/**
 * Legend chips for the violation layer. Returns React nodes so the canvas shell
 * can render a colour-blind-safe legend (colour + shape + label, never colour
 * alone — per PDL §Principle 3).
 */
export function ViolationLegend() {
  const chips = [
    { label: 'Critical', token: 'sevCritical' as const, mark: '↯' },
    { label: 'Warning', token: 'sevWarning' as const, mark: '⚠' },
    { label: 'Normal', token: 'sevNormal' as const, mark: '●' },
    { label: 'Selected', token: 'sevSelected' as const, mark: '◆' },
  ];
  return (
    <div className="flex flex-wrap gap-2 text-caption">
      {chips.map(({ label, token, mark }) => {
        const rgba = toRgba(DARK[token], 1);
        return (
          <span
            key={label}
            className="flex items-center gap-1 px-2 py-1 rounded border border-border/60 bg-bg-elevated/90"
            style={{
              color: `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, 1)`,
              borderColor: `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, 0.5)`,
            }}
          >
            <span aria-hidden="true">{mark}</span>{label}
          </span>
        );
      })}
    </div>
  );
}

interface VoltageHeatmapProps {
  buses: Array<{
    bus_id: string;
    lat: number;
    lon: number;
    voltage_pu: number;
    violation?: boolean;
  }>;
  showHeatmap: boolean;
}

export function createVoltageHeatmapLayer({ buses, showHeatmap }: VoltageHeatmapProps) {
  if (!showHeatmap || buses.length === 0) return null;

  const data = buses.map((bus) => ({
    ...bus,
    coordinates: [bus.lon, bus.lat] as [number, number],
    // Normalize: 0.95 pu = 0 (blue), 1.00 pu = 0.33 (green), 1.05 pu = 0.66 (amber), 1.10+ pu = 1 (red)
    // For violations < 0.95: 0.90 pu = -0.33 (dark blue), 0.85 pu = -0.66 (darker blue)
    voltageNormalized: Math.max(-1, Math.min(2, (bus.voltage_pu - 1.0) / 0.1 + 0.5)),
  }));

  const underVoltage = toRgba(DARK.rampVoltage[0], 1);   // #1E40AF
  const nominalLow = toRgba(DARK.rampVoltage[1], 1);     // #10B981
  const nominal = toRgba(DARK.rampVoltage[2], 1);        // #22C55E
  const high = toRgba(DARK.rampVoltage[3], 1);           // #F59E0B (amber stop — data ramp only)
  const critical = toRgba(DARK.rampVoltage[4], 1);       // #DC2626

  return new ScatterplotLayer({
    id: 'voltage-heatmap',
    data,
    getPosition: (d) => d.coordinates,
    getFillColor: (d) => {
      const v = Math.max(0, Math.min(1, d.voltageNormalized));
      if (v < 0.33) {
        const t = v / 0.33;
        return [
          Math.round(underVoltage[0] * t + nominalLow[0] * (1 - t)),
          Math.round(underVoltage[1] * t + nominalLow[1] * (1 - t)),
          Math.round(underVoltage[2] * t + nominalLow[2] * (1 - t)),
          180,
        ];
      } else if (v < 0.5) {
        const t = (v - 0.33) / 0.17;
        return [
          Math.round(nominalLow[0] * (1 - t) + nominal[0] * t),
          Math.round(nominalLow[1] * (1 - t) + nominal[1] * t),
          Math.round(nominalLow[2] * (1 - t) + nominal[2] * t),
          180,
        ];
      } else if (v < 0.66) {
        return [nominal[0], nominal[1], nominal[2], 180];
      } else if (v < 0.83) {
        const t = (v - 0.66) / 0.17;
        return [
          Math.round(nominal[0] * (1 - t) + high[0] * t),
          Math.round(nominal[1] * (1 - t) + high[1] * t),
          Math.round(nominal[2] * (1 - t) + high[2] * t),
          180,
        ];
      } else {
        return [critical[0], critical[1], critical[2], 200];
      }
    },
    getRadius: 20,
    radiusMinPixels: 15,
    radiusMaxPixels: 60,
    pickable: false,
  });
}

interface LoadingHeatmapProps {
  elements: Array<{
    element_id: string;
    lat: number;
    lon: number;
    loading_pct: number;
    type: 'line' | 'transformer';
  }>;
  showHeatmap: boolean;
}

export function createLoadingHeatmapLayer({ elements, showHeatmap }: LoadingHeatmapProps) {
  if (!showHeatmap || elements.length === 0) return null;

  const data = elements.map((el) => ({
    ...el,
    coordinates: [el.lon, el.lat] as [number, number],
    loadingNormalized: Math.max(0, Math.min(1, el.loading_pct / 150)),
  }));

  const normal = toRgba(DARK.rampLoading[0], 1);   // #075985
  const high = toRgba(DARK.rampLoading[1], 1);     // #00C0EF

  return new ScatterplotLayer({
    id: 'loading-heatmap',
    data,
    getPosition: (d) => d.coordinates,
    getFillColor: (d) => {
      const v = d.loadingNormalized;
      // Single-hue sequential ramp: blue → cyan. Severity is conveyed by
      // discrete threshold chips + text, never by hue alone.
      if (v < 0.33) {
        return [normal[0], normal[1], normal[2], 150];
      } else if (v < 0.5) {
        const t = (v - 0.33) / 0.17;
        return [
          Math.round(normal[0] * (1 - t) + high[0] * t),
          Math.round(normal[1] * (1 - t) + high[1] * t),
          Math.round(normal[2] * (1 - t) + high[2] * t),
          180,
        ];
      } else if (v < 0.66) {
        return [high[0], high[1], high[2], 200];
      } else if (v < 0.83) {
        return [criticalRed()[0], criticalRed()[1], criticalRed()[2], 200];
      } else {
        return [153, 27, 27, 220];
      }
    },
    getRadius: 25,
    radiusMinPixels: 20,
    radiusMaxPixels: 80,
    pickable: false,
  });
}

function criticalRed(): [number, number, number, number] {
  return toRgba(DARK.sevCritical, 1);
}
