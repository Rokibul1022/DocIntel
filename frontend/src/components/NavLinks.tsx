"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { AlertIcon, SearchIcon, StackIcon, UploadIcon } from "@/components/Icons";

const NAVIGATION = [
  { href: "/", label: "Upload", icon: UploadIcon },
  { href: "/documents", label: "Documents", icon: StackIcon },
  { href: "/review", label: "Review", icon: AlertIcon },
  { href: "/search", label: "Search", icon: SearchIcon },
];

export function NavLinks() {
  const pathname = usePathname();
  return (
    <ul className="flex flex-wrap items-center gap-1">
      {NAVIGATION.map(({ href, label, icon: Icon }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <li key={href}>
            <Link
              href={href}
              aria-current={active ? "page" : undefined}
              className={`flex items-center gap-2 rounded-full px-3.5 py-1.5 text-sm font-medium transition ${
                active
                  ? "bg-linear-to-r from-brand-600 to-sky-600 text-white shadow-md shadow-brand-200"
                  : "text-neutral-600 hover:bg-brand-50 hover:text-brand-700"
              }`}
            >
              <Icon />
              {label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
