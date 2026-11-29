import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

export type ReportLayer = 'run' | 'community' | 'asset';

const LAYERS: ReportLayer[] = ['run', 'community', 'asset'];

interface LayerSwitcherProps {
  currentLayer: ReportLayer;
  onLayerChange: (layer: ReportLayer) => void;
  disabled?: boolean;
  className?: string;
  /** Prefix for the tab / panel ids, so a page can host more than one. */
  idPrefix?: string;
}

/**
 * Report layer switcher — Product Design Lead, Stage 1 content spec §2.3.
 *
 * Real copy (`Run` / `Community` / `Asset`), a proper tablist with a roving
 * tabindex, and arrow-key navigation: the tabs are one tab stop, and the
 * arrow keys (plus Home/End) move between them. Every tab points at a panel
 * with `aria-controls`; the panels are rendered by the page.
 *
 * When a layer is switched with the keyboard the focus moves into the panel
 * that was just activated (Stage 1 content spec §4.3 step 5: the expected
 * landing is the panel content), so the reader is not left on a tab button
 * whose panel has already swapped underneath it.
 */
export function LayerSwitcher({
  currentLayer,
  onLayerChange,
  disabled = false,
  className = '',
  idPrefix = 'report-layer',
}: LayerSwitcherProps) {
  const { t } = useTranslation('report');
  const [moveFocusToPanel, setMoveFocusToPanel] = useState(false);

  // The panel is focused after the new layer has been committed: before that
  // the panel is still `hidden` and a browser refuses to focus it.
  useEffect(() => {
    if (!moveFocusToPanel) return;
    const panel = document.getElementById(`${idPrefix}-panel-${currentLayer}`);
    if (panel instanceof HTMLElement) {
      panel.focus();
      setMoveFocusToPanel(false);
    }
  }, [currentLayer, moveFocusToPanel, idPrefix]);

  function handleKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const index = LAYERS.indexOf(currentLayer);
    let next = -1;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      next = (index + 1) % LAYERS.length;
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      next = (index - 1 + LAYERS.length) % LAYERS.length;
    } else if (event.key === 'Home') {
      next = 0;
    } else if (event.key === 'End') {
      next = LAYERS.length - 1;
    }
    if (next < 0) return;
    event.preventDefault();
    const layer = LAYERS[next];
    onLayerChange(layer);
    setMoveFocusToPanel(true);
  }

  return (
    <div
      className={`flex items-center gap-1 bg-surface/50 rounded-lg p-1 border border-border/30 ${className}`}
      role="tablist"
      aria-label={t('layer.ariaLabel')}
      onKeyDown={handleKeyDown}
    >
      {LAYERS.map((layer) => {
        const isActive = currentLayer === layer;
        return (
          <button
            key={layer}
            id={`${idPrefix}-tab-${layer}`}
            type="button"
            role="tab"
            aria-selected={isActive}
            aria-controls={`${idPrefix}-panel-${layer}`}
            tabIndex={isActive ? 0 : -1}
            onClick={() => !disabled && onLayerChange(layer)}
            disabled={disabled}
            className={`
              flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-all
              ${isActive
                ? 'bg-surface text-text shadow-sm tab-active'
                : 'text-text-muted hover:text-text hover:bg-surface/50'}
              ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
            `}
          >
            <span>{t(`layer.${layer}`)}</span>
          </button>
        );
      })}
    </div>
  );
}

export default LayerSwitcher;
