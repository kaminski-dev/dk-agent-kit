import type { Ticket } from "./api.ts";
import type { createLabelMenu } from "./labelMenu.ts";
import { useStore } from "./store.ts";

interface Props {
  menu: ReturnType<typeof createLabelMenu>;
  ticket: Ticket;
  onToggle(labelId: string): void;
}

export function LabelMenu({ menu, ticket, onToggle }: Props) {
  const { ticketId, options, loading, error } = useStore(menu.store);
  if (ticketId !== ticket.id) return <button onClick={() => menu.open(ticket.id)}>Labels</button>;
  return (
    <div role="menu">
      <button onClick={menu.close}>Close</button>
      {loading && <p>Loading…</p>}
      {error && <p role="alert">Something went wrong with the labels: {error}</p>}
      {options.map((o) => (
        <label key={o.id}>
          <input type="checkbox" checked={ticket.labels.includes(o.id)} onChange={() => onToggle(o.id)} />
          {o.name}
          {o.suggested && <em> suggested</em>}
        </label>
      ))}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const input = e.currentTarget.elements.namedItem("name") as HTMLInputElement;
          if (input.value.trim() === "" || loading) return;
          void menu.create(input.value.trim());
          input.value = "";
        }}
      >
        <input name="name" aria-label="New label" />
      </form>
    </div>
  );
}
