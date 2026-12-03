// Temporary reference artwork requested for visual parity. Replace this directory
// with Runr artwork before launch; sources and hashes live beside the assets.
export const guidanceArtwork = name => `/images/reference-guidance/${name}`;

export function SprintArtwork({ animated = false, className = '' }) {
  if (!animated) return <img className={`runr-sprint-artwork ${className}`} src={guidanceArtwork('sprint.svg')} alt="" aria-hidden="true" />;
  return <span className={`runr-sprint-artwork runr-sprint-artwork--glowing ${className}`} aria-hidden="true">
    <img src={guidanceArtwork('sprint-gradient.png')} alt="" />
    <span className="runr-sprint-artwork__effects"><img src={guidanceArtwork('sprint-glow.svg')} alt="" /><img src={guidanceArtwork('sprint-glow-reverse.svg')} alt="" /></span>
    <img className="runr-sprint-artwork__lightning" src={guidanceArtwork('sprint-lightning.svg')} alt="" />
  </span>;
}
