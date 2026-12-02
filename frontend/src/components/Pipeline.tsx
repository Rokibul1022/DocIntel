import {
  ScanIcon,
  SearchIcon,
  ShieldIcon,
  SparkIcon,
  UploadIcon,
} from "@/components/Icons";
import { card } from "@/lib/ui";

const STEPS = [
  { name: "Add files", detail: "PDF, images, sheets", icon: UploadIcon, tile: "bg-brand-500" },
  { name: "Read text", detail: "Digital or OCR", icon: ScanIcon, tile: "bg-sky-600" },
  { name: "Extract", detail: "Invoice fields", icon: SparkIcon, tile: "bg-[#c2459c]" },
  { name: "Verify", detail: "Rules and cross-checks", icon: ShieldIcon, tile: "bg-[#0f8f74]" },
  { name: "Find", detail: "Words or meaning", icon: SearchIcon, tile: "bg-[#c4561a]" },
];

/** An animated picture of what happens to a document. */
export function Pipeline() {
  return (
    <ol className={`${card} flex flex-col gap-2 p-5 md:flex-row md:items-start md:gap-0`}>
      {STEPS.map(({ name, detail, icon: Icon, tile }, index) => (
        <li
          key={name}
          className="stagger flex items-center gap-3 md:flex-1 md:flex-col md:gap-2 md:text-center"
          style={{ "--i": index } as React.CSSProperties}
        >
          <div className="relative flex items-center justify-center md:w-full">
            {index < STEPS.length - 1 && (
              // A dashed connector that appears to move toward the next step.
              <span
                aria-hidden
                className="absolute left-1/2 top-1/2 hidden h-0.5 w-full -translate-y-1/2 animate-flow bg-[linear-gradient(90deg,var(--color-brand-200)_8px,transparent_8px)] bg-[length:16px_2px] md:block"
              />
            )}
            <span
              className={`relative z-10 flex size-12 animate-float items-center justify-center rounded-2xl text-white shadow-lg ${tile}`}
              style={{ animationDelay: `${index * 0.35}s` }}
            >
              <Icon className="size-6" />
            </span>
          </div>
          <div>
            <p className="text-sm font-semibold">{name}</p>
            <p className="text-xs text-neutral-500">{detail}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
