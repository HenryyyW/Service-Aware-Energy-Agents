import { ScatterplotLayer } from '@deck.gl/layers';
import { type Building } from '../../../api/types';
import { cssVarRgba, DARK, toRgba } from '../../../styles/palette';

interface LMPLayerProps {
  buildings: Building[];
  lmpPrices: Record<string, number>;
  timestepData: Record<string, any>;
  selectedBuildingId: string | null;
  onSelect: (buildingId: string) => void;
}

export function createLMPLayer({
  buildings,
  lmpPrices,
  timestepData,
  selectedBuildingId,
  onSelect,
}: LMPLayerProps) {
  if (!lmpPrices || Object.keys(lmpPrices).length === 0) return null;

  const prices = Object.values(lmpPrices);
  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);
  const priceSpread = maxPrice - minPrice;

  const data = buildings.map((building) => {
    const lmp = lmpPrices[building.building_id] || 0;
    const buildingData = timestepData[building.building_id] || {};
    const load = buildingData.net_electricity_consumption || 0;
    const pvGen = buildingData.solar_generation || 0;
    const netFlow = pvGen - load;

    // Normalize price to 0-1 for color mapping
    const normalizedPrice = priceSpread > 0 ? (lmp - minPrice) / priceSpread : 0.5;

    return {
      ...building,
      lmp,
      load,
      pvGen,
      netFlow,
      normalizedPrice,
      isSelected: building.building_id === selectedBuildingId,
      minPrice,
      maxPrice,
      priceSpread,
    };
  });

  const lowPrice = toRgba(DARK.rampPrice[0], 1);   // #005d94
  const highPrice = toRgba(DARK.rampPrice[1], 1);  // #00C0EF

  const getFillColor = (d: any): [number, number, number, number] => {
    if (d.isSelected) return cssVarRgba('sevSelected', 1);

    // IEEE-blue sequential ramp (low -> high price): reads palette rampPrice token.
    const t = d.normalizedPrice;
    return [
      Math.round(lowPrice[0] * (1 - t) + highPrice[0] * t),
      Math.round(lowPrice[1] * (1 - t) + highPrice[1] * t),
      Math.round(lowPrice[2] * (1 - t) + highPrice[2] * t),
      220,
    ];
  };

  const getRadius = (d: any): number => {
    // Base radius with slight variation based on price
    return 0.00008 + (d.normalizedPrice * 0.00004);
  };

  return new ScatterplotLayer({
    id: 'lmp-prices',
    data,
    getPosition: (d) => [d.location?.lon || 0, d.location?.lat || 0],
    getFillColor,
    getRadius,
    pickable: true,
    onClick: (info: any) => {
      if (info.object) {
        onSelect(info.object.building_id);
      }
    },
    updateTriggers: {
      getFillColor: [lmpPrices, selectedBuildingId],
      getRadius: [lmpPrices],
    },
  });
}

// Legend helper for LMP layer — ramp reads palette rampPrice token.
export function getLMPColorScale(minPrice: number, maxPrice: number, steps = 5): Array<{ price: number; color: string; label: string }> {
  const scale = [];
  const low = toRgba(DARK.rampPrice[0], 1);   // #005d94
  const high = toRgba(DARK.rampPrice[1], 1);  // #00C0EF
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const price = minPrice + (maxPrice - minPrice) * t;
    const r = Math.round(low[0] * (1 - t) + high[0] * t);
    const g = Math.round(low[1] * (1 - t) + high[1] * t);
    const b = Math.round(low[2] * (1 - t) + high[2] * t);
    scale.push({
      price,
      color: `rgb(${r}, ${g}, ${b})`,
      label: `$${price.toFixed(3)}/kWh`,
    });
  }
  return scale;
}