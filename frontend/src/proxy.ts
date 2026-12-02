import { NextResponse, type NextRequest } from "next/server";

import { hostAllowed } from "@/lib/guard";

// Pages contain document data, so they are only served under an expected host name.
export function proxy(request: NextRequest) {
  if (!hostAllowed(request.headers.get("host"), process.env.ALLOWED_HOSTS)) {
    return new NextResponse("This host name is not allowed.", { status: 403 });
  }
  return NextResponse.next();
}

// API routes are excluded: the proxy layer would buffer and cap large uploads.
// They apply the same check themselves.
export const config = { matcher: ["/((?!api/|_next/).*)"] };
