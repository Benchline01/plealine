// Wordmark: a folded file corner over a ledger line.
export default function Mark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M5 2.5h9.5L19 7v14.5H5z" fill="#1e5a47" />
      <path d="M14.5 2.5V7H19" fill="#7fb3a0" />
      <path d="M8 12h8M8 15.5h8M8 19h5" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
