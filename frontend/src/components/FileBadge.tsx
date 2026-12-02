import { FileIcon, ImageIcon, SheetIcon } from "@/components/Icons";
import { fileKind, type FileKind } from "@/lib/visual";

const STYLES: Record<FileKind, { box: string; icon: typeof FileIcon }> = {
  pdf: { box: "bg-pdf/12 text-pdf", icon: FileIcon },
  image: { box: "bg-image/12 text-image", icon: ImageIcon },
  sheet: { box: "bg-sheet/15 text-[#0f8f74]", icon: SheetIcon },
  other: { box: "bg-neutral-100 text-neutral-500", icon: FileIcon },
};

/** A colored tile showing the file type, with the extension written under the icon. */
export function FileBadge({ name, size = "small" }: { name: string; size?: "small" | "large" }) {
  const { box, icon: Icon } = STYLES[fileKind(name)];
  const extension = (name.split(".").pop() ?? "").slice(0, 4).toUpperCase();
  const large = size === "large";
  return (
    <span
      aria-hidden
      className={`flex shrink-0 flex-col items-center justify-center rounded-xl ${box} ${
        large ? "size-14" : "size-10"
      }`}
    >
      <Icon className={large ? "size-6" : "size-4"} />
      <span className="mt-0.5 text-[9px] font-bold leading-none">{extension}</span>
    </span>
  );
}
