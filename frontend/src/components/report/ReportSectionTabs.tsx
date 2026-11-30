import { useEffect, useRef, useState, type ReactNode } from 'react';

export type ReportSection = 'report' | 'settlement';

interface ReportSectionTabDef {
  value: ReportSection;
  label: string;
}

interface ReportSectionTabsProps {
  /** The section that is currently shown. */
  value: ReportSection;
  onValueChange: (section: ReportSection) => void;
  /** The sections, in reading order. */
  sections: ReportSectionTabDef[];
  /** The content of every section; every section is rendered (hidden ones are
   *  `hidden`, so the DOM stays stable when the section changes). */
  panels: Record<ReportSection, ReactNode>;
  idPrefix?: string;
  ariaLabel?: string;
  className?: string;
}

/**
 * Report sections — Product Design Lead, Stage 1 content spec §2.3 / §4.3.
 *
 * One tablist with the two report sections (`Report` / `Settlement`). The
 * tabs are a single tab stop with a roving tabindex; the arrow keys (plus
 * Home/End) switch section **and** move the focus into the panel that was
 * just activated, so a keyboard user lands on the content instead of on a
 * tab button whose panel has already swapped underneath them.
 *
 * The layer switcher (`Run` / `Community` / `Asset`) lives inside the
 * `Report` section: it is a second, nested tablist for the layers of the
 * report body.
 */
export function ReportSectionTabs({
  value,
  onValueChange,
  sections,
  panels,
  idPrefix = 'report-section',
  ariaLabel = 'Report sections',
  className = '',
}: ReportSectionTabsProps) {
  const [moveFocusToPanel, setMoveFocusToPanel] = useState(false);
  const panelRefs = useRef<Record<string, HTMLDivElement | null>>({});

  // The panel is focused after the new section has been committed: before
  // that the panel is still `hidden` and a browser refuses to focus it.
  useEffect(() => {
    if (!moveFocusToPanel) return;
    const panel = panelRefs.current[value];
    if (panel) {
      panel.focus();
      setMoveFocusToPanel(false);
    }
  }, [value, moveFocusToPanel]);

  function activate(next: ReportSection, focusPanel: boolean) {
    onValueChange(next);
    if (focusPanel) setMoveFocusToPanel(true);
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const index = sections.findIndex((section) => section.value === value);
    if (index < 0) return;
    let next = -1;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      next = (index + 1) % sections.length;
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      next = (index - 1 + sections.length) % sections.length;
    } else if (event.key === 'Home') {
      next = 0;
    } else if (event.key === 'End') {
      next = sections.length - 1;
    }
    if (next < 0) return;
    event.preventDefault();
    activate(sections[next].value, true);
  }

  return (
    <div className={className}>
      <div
        role="tablist"
        aria-label={ariaLabel}
        onKeyDown={handleKeyDown}
        className="flex items-center gap-1 bg-surface/50 rounded-lg p-1 border border-border/30 mb-4 w-fit"
      >
        {sections.map((section) => {
          const isActive = section.value === value;
          return (
            <button
              key={section.value}
              id={`${idPrefix}-tab-${section.value}`}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-controls={`${idPrefix}-panel-${section.value}`}
              tabIndex={isActive ? 0 : -1}
              onClick={() => activate(section.value, false)}
              className={`
                flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-all
                ${isActive
                  ? 'bg-surface text-text shadow-sm tab-active'
                  : 'text-text-muted hover:text-text hover:bg-surface/50'}
                cursor-pointer
              `}
            >
              <span>{section.label}</span>
            </button>
          );
        })}
      </div>

      {sections.map((section) => (
        <div
          key={section.value}
          role="tabpanel"
          id={`${idPrefix}-panel-${section.value}`}
          aria-labelledby={`${idPrefix}-tab-${section.value}`}
          tabIndex={-1}
          hidden={section.value !== value}
          ref={(node) => {
            panelRefs.current[section.value] = node;
          }}
        >
          {panels[section.value]}
        </div>
      ))}
    </div>
  );
}

export default ReportSectionTabs;
