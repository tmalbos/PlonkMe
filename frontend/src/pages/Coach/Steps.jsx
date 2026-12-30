/** The route through the questions: done stops are ticked, the current one is lit. */
export default function Steps({ at, names }) {
  return <ol className="route">
    {names.map((name, i) => <li key={name} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
      <span>{i < at ? "✓" : i + 1}</span>{name}
    </li>)}
  </ol>;
}
