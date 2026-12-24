"use client";

import Link from "next/link";
import type { Area } from "@/lib/types";

/** Pictures for the fictional demo site only. Other organisations' areas have no illustration. */
const SCENES: Record<string, { img: string; text: string }> = {
  "AREA-GEN": { img: "/demo/generation.jpg", text: "Turbine hall, fuel tanks and high-voltage switchyard" },
  "AREA-COAST": { img: "/demo/coast.jpg", text: "Seawall, cooling-water channel and pump house" },
  "AREA-SOLAR": { img: "/demo/solar.jpg", text: "Twelve rows of solar panels, inverters and access road" },
  "AREA-SEC-PERIM": { img: "/demo/secure-perimeter.jpg", text: "South fence line, gate and open ground outside" },
  "AREA-SEC-YARD": { img: "/demo/secure-yard.jpg", text: "Vehicle yard, deliveries and site works" },
  "AREA-SEC-CORE": { img: "/demo/secure-stores.jpg", text: "Four stores buildings and internal roads" },
};

export function SiteGlance({ areas }: { areas?: Area[] }) {
  const shown = (areas ?? []).filter((a) => SCENES[a.id]);
  if (!shown.length) return null;
  return (
    <section aria-label="The monitored site">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-sm font-semibold text-ink">The monitored site</h2>
        <span className="text-[11px] text-muted">AI-generated illustrations of a fictional facility</span>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {shown.map((a) => (
          <Link key={a.id} href={`/operational-picture?area=${a.id}`} className="group relative block aspect-[16/8] overflow-hidden rounded-xl border border-line hover:border-accent">
            <img src={SCENES[a.id].img} alt="" className="absolute inset-0 size-full object-cover transition-transform duration-500 motion-safe:group-hover:scale-[1.03]" />
            <div className="absolute inset-0 bg-gradient-to-t from-[#030a14] via-[#030a14]/45 to-transparent" />
            <div className="absolute inset-x-0 bottom-0 p-3.5">
              <div className="text-[13.5px] font-semibold text-white">{a.name}</div>
              <div className="text-[12px] text-[#c3d2e2]">{SCENES[a.id].text}</div>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}
