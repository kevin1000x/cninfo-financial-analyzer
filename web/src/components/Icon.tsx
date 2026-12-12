const paths = {
  file: "M13 3H5v18h14V9l-6-6Z M13 3v6h6M9 13h6m-6 4h4",
  batch: "M3 20h18M5 16v-5h3v5m3 0V4h3v12m3 0V8h3v8",
  audit: "M19 8V4H5v16h6M9 8h5m-5 4h2 M20 15a4 4 0 1 1-8 0 4 4 0 1 1 8 0Zm-1 3 3 3",
  history: "M3 5v5h5M3.4 10A9 9 0 1 1 4 16M12 7v5l3 2",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5",
  close: "m6 6 12 12M18 6 6 18",
  check: "m4 12 5 5L20 6",
  arrowUpRight: "M6 18 18 6M6 6h12v12",
  arrowRight: "M4 12h16m-7-7 7 7-7 7",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  rerun: "M4 5v5h5m-5 0a8 8 0 1 1 1 7M10 9l5 3-5 3Z",
  refresh: "M4 4v6h6m10 10v-6h-6M4 10a8 8 0 0 1 15-2M20 14a8 8 0 0 1-15 2",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  info: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5m0-9v.4",
  settings: "M3 7h4m5 0h9M3 17h9m5 0h4M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  progress: "M21 12a9 9 0 1 1-9-9M12 3v9h9M16 4l.1.1m3 2.9.1.1",
  plus: "M4 12h16M12 4v16",
  terminal: "m4 6 6 6-6 6m9 0h7",
};

export function Icon({ name, size = 16 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"
      className="shrink-0" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}
