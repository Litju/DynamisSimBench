import { Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "@tanstack/react-router";
import { useLaboratoryStore } from "../laboratory/store";
import { useUiStore } from "../store/ui";
import { MODULE_GROUPS, resolveEntry } from "./modules";

export function Commands({ workspaceId }: { workspaceId: string | null }) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const [term, setTerm] = useState("");
  const [index, setIndex] = useState(0);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);

  const commands = MODULE_GROUPS.flatMap(group => group.entries.flatMap(entry => {
    const link = resolveEntry(entry, workspaceId);
    if (link.kind !== "link") return [];
    return [{ label: entry.label, group: group.label, run: () => {
      if (link.folio) useLaboratoryStore.getState().setFolio(link.folio);
      void router.navigate({
        to: link.to,
        ...(link.params && { params: link.params }),
        ...(link.search && { search: link.search }),
        ...(link.hash && { hash: link.hash }),
      });
    }}];
  }));
  commands.push({ label: "Toggle color theme", group: "Appearance", run: useUiStore.getState().toggleTheme });
  const items = commands.filter(item =>
    (item.label + " " + item.group).toLowerCase().includes(term.toLowerCase().trim()));
  const current = Math.min(index, items.length - 1);
  useEffect(() => {
    if (open) dialog.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: "nearest" });
  }, [open, current, term]);
  const choose = (i: number) => {
    if (!items[i]) return;
    dialog.current?.close();
    items[i].run();
  };
  return <>
    <button className="wb-search" type="button" aria-label="Search · Find command" aria-keyshortcuts="Control+k Meta+k" onClick={() => setOpen(true)}><Search size={16} aria-hidden /><span>Search</span><kbd>Ctrl K</kbd></button>
    {open && <dialog ref={dialog} aria-label="Command palette" className="wb-commands"
      onClose={() => { setTerm(""); setIndex(0); setOpen(false); }}>
      <div className="flex items-center gap-3 border-b border-line p-3">
        <input autoFocus role="combobox" aria-label="Find command" aria-expanded="true" aria-controls="command-options"
          aria-activedescendant={current < 0 ? undefined : "command-" + current}
          className="min-w-0 flex-1 p-2" placeholder="Find a view or command…" value={term}
          autoComplete="off" onChange={e => { setTerm(e.target.value); setIndex(0); }}
          onKeyDown={e => {
            if (e.nativeEvent.isComposing || !items.length) return;
            if (e.key === "Enter") choose(current);
            else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              setIndex((current + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length);
            } else return;
            e.preventDefault();
          }} />
        <button type="button" onClick={() => dialog.current?.close()}>Esc</button>
      </div>
      <div id="command-options" role="listbox" aria-label="Commands" className="max-h-[48vh] overflow-auto p-2">
        {items.map((item, i) => <button key={item.group + item.label} role="option" tabIndex={-1}
          id={"command-" + i} type="button" aria-selected={i === current} onClick={() => choose(i)}
          className="flex w-full justify-between gap-4 rounded px-3 py-2 text-left hover:bg-hover aria-selected:bg-accent-soft">
          {item.label}<small className="text-ink-3">{item.group}</small>
        </button>)}
      </div>
      {!items.length && <p role="status" className="p-4">No matching commands.</p>}
    </dialog>}
  </>;
}
