import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "VeriRAG Document Intelligence",
    short_name: "VeriRAG",
    description: "Ask your PDFs and see the evidence.",
    start_url: "/",
    display: "standalone",
    background_color: "#f3f7f3",
    theme_color: "#132d26",
    icons: [{ src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" }],
  };
}
