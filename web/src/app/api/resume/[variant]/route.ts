import { NextRequest, NextResponse } from "next/server";
import path from "path";
import fs from "fs";
import { getResumeFile } from "@/lib/db";

// Resume names come from the profile's resumes.yaml: letters (any language),
// digits, spaces and _ - . & + ( ) '. No slashes, so a name is never a path.
const VARIANT_RE = /^[\p{L}\p{N}_ .&+()'-]{1,64}$/u;

function sanitizeFilename(name: string): string {
  return name.replace(/[^A-Za-z0-9._-]/g, "_");
}

function decodeVariant(raw: string): string | null {
  // Names never contain "%", so decoding once is safe whether or not the
  // framework already decoded the segment.
  if (!raw.includes("%")) return raw;
  try {
    return decodeURIComponent(raw);
  } catch {
    return null;
  }
}

function findResumeOnDisk(variant: string): Buffer | null {
  const fileName = `${variant}.pdf`;
  const dirs: string[] = [];
  if (process.env.RESUMES_DIR) dirs.push(process.env.RESUMES_DIR);
  dirs.push(path.resolve(process.cwd(), "..", "profile", "resumes"));
  dirs.push(path.resolve(process.cwd(), "profile", "resumes"));

  for (const dir of dirs) {
    const filePath = path.join(dir, fileName);
    if (path.dirname(filePath) === path.resolve(dir) && fs.existsSync(filePath)) {
      return fs.readFileSync(filePath);
    }
  }
  return null;
}

export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ variant: string }> }
) {
  const variant = decodeVariant((await params).variant);

  if (!variant || !VARIANT_RE.test(variant) || variant.startsWith(".")) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  let fromDb: { filename: string; content: Buffer } | null = null;
  try {
    fromDb = await getResumeFile(variant);
  } catch (err) {
    console.error("Failed to fetch resume from database:", err);
  }

  let content: Buffer;
  let filename: string;

  if (fromDb) {
    content = fromDb.content;
    filename = fromDb.filename;
  } else {
    const file = findResumeOnDisk(variant);
    if (!file) {
      return NextResponse.json({ error: "Not found" }, { status: 404 });
    }
    content = file;
    filename = `${variant}.pdf`;
  }

  return new NextResponse(new Uint8Array(content), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `inline; filename="${sanitizeFilename(filename)}"`,
      "Cache-Control": "private, max-age=300",
    },
  });
}
