export default function CvIcon({name, size=20}) {
  return <svg className="cv-icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {name==='check' ? <path d="m6 12 4 4 8-8"/>
      : name==='warning' ? <><path d="M12 6v7"/><circle cx="12" cy="17" r="1.2" fill="currentColor" stroke="none"/></>
        : name==='minus' ? <path d="M6 12h12"/>
          : name==='help' ? <><path d="M9 8a3 3 0 0 1 6 0c0 2-3 2-3 5"/><circle cx="12" cy="17" r="1.2" fill="currentColor" stroke="none"/></>
            : name==='back' ? <path d="m10 6-6 6 6 6M4 12h16"/>
              : <path d="m7 7 10 10M17 7 7 17"/>}
  </svg>;
}
