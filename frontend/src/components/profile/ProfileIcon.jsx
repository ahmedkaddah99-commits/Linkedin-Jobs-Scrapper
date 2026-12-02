const paths = {
  edit: <><path d="m14 5 5 5M3 17l-1 5 5-1L21 7a3.54 3.54 0 0 0-5-5L3 17ZM10 22h12" /></>,
  location: <><path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></>,
  mail: <><rect x="2" y="4" width="20" height="16" rx="3"/><path d="m3 6 9 7 9-7"/></>,
  phone: <path d="M21 16v4a2 2 0 0 1-2 2C10 22 2 14 2 5a2 2 0 0 1 2-2h4l2 5-3 2c2 4 3 5 7 7l2-3 5 2ZM15 2c4 0 7 3 7 7M15 6c2 0 3 1 3 3"/>,
  linkedin: <><rect x="2" y="2" width="20" height="20" rx="3" fill="currentColor" stroke="none"/><path d="M7 10v8M11 18v-8m0 4c0-5 6-5 6 0v4" stroke="white"/><circle cx="7" cy="6.5" r="1" fill="white" stroke="none"/></>,
  folder: <path d="M3 8V5a2 2 0 0 1 2-2h5l3 4h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8h18"/>,
  chevron: <path d="m9 5 7 7-7 7"/>,
  trash: <><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/></>,
  grip: <>{[5,12,19].flatMap(y => [8,16].map(x=><circle key={`${x}-${y}`} cx={x} cy={y} r="1.5" fill="currentColor" stroke="none"/>))}</>,
  info: <><circle cx="12" cy="12" r="10" fill="currentColor" stroke="none"/><path d="M12 11v6" stroke="white"/><circle cx="12" cy="7" r="1" fill="white" stroke="none"/></>,
  secure: <><path d="M19 20h-8a9 9 0 1 1 9-9v5l2 5Z" fill="#00dfa1"/><path d="M9 7v4m5-4v4"/></>,
  link: <><path d="m10 14 4-4M7 15l-2 2a4 4 0 0 0 6 6l4-4m2-10 2-2a4 4 0 0 0-6-6L9 5"/></>,
};
export default function ProfileIcon({ name, ...props }) { return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{paths[name] || paths.link}</svg>; }
