/** The mark: the rim of a turntable platter, whose dots a strobe light makes stand
 *  still when the speed is right. Drawn in currentColor on the accent tile; the
 *  favicon and the installed-app icons are the same drawing. */
export default function BpmMark({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <circle cx="4.6" cy="6" r="1.15" />
      <circle cx="8.3" cy="6" r="1.15" />
      <circle cx="12.0" cy="6" r="1.15" />
      <circle cx="15.7" cy="6" r="1.15" />
      <circle cx="19.4" cy="6" r="1.15" />
      <circle cx="4.65" cy="11.4" r="1.75" />
      <circle cx="9.55" cy="11.4" r="1.75" />
      <circle cx="14.45" cy="11.4" r="1.75" />
      <circle cx="19.35" cy="11.4" r="1.75" />
      <circle cx="5.3" cy="18" r="2.5" />
      <circle cx="12.0" cy="18" r="2.5" />
      <circle cx="18.7" cy="18" r="2.5" />
    </svg>
  );
}
