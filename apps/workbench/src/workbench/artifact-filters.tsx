/** View controls only. No artifact, API client or workspace identifier is passed here. */
export function ArtifactFilters({
  filter, setFilter, invalidOnly, setInvalidOnly, shown, total, selectionHidden,
}: {
  filter: string;
  setFilter(value: string): void;
  invalidOnly: boolean;
  setInvalidOnly(value: boolean): void;
  shown: number;
  total: number;
  selectionHidden: boolean;
}) {
  return (
    <div className="flex flex-col gap-2 text-xs">
      <input
        type="search"
        aria-label="Filter artifacts"
        placeholder="Find by name or path"
        autoComplete="off"
        spellCheck={false}
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
        className="min-w-0 rounded border border-line-2 bg-sunk px-2 py-2 text-ink focus-visible:outline-accent"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={invalidOnly}
            onChange={(event) => setInvalidOnly(event.target.checked)} />
          Invalid only
        </label>
        {(filter || invalidOnly) && (
          <button type="button" className="text-accent underline" onClick={() => {
            setFilter("");
            setInvalidOnly(false);
          }}>Clear filters</button>
        )}
      </div>
      <span aria-live="polite" className="text-ink-3">
        {filter.trim() || invalidOnly ? `${shown} of ${total} shown` : ""}
        {selectionHidden && " · Selection hidden by filters"}
      </span>
    </div>
  );
}
