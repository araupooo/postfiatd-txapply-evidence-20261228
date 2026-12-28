#!/usr/bin/env bash
# Verify pinned upstream file hashes. Usage: bash verify-upstream-pin.sh [UPSTREAM_DIR]
# Pinned commit: 0085a1ff885d6a446369cf73a4430f75af22be55
set -u
UP="${1:-${UPSTREAM_DIR:-}}"
if [ -z "$UP" ] || [ ! -d "$UP" ]; then
  echo "SKIP upstream directory not provided; pinned commit 0085a1ff885d6a446369cf73a4430f75af22be55"
  exit 0
fi
fail=0
check() {
  exp="$1"; rel="$2"
  if [ ! -f "$UP/$rel" ]; then echo "MISSING $rel"; fail=1; return; fi
  got="$(sha256sum "$UP/$rel" | awk '{print $1}')"
  if [ "$got" = "$exp" ]; then echo "OK $rel $got"; else echo "MISMATCH $rel expected=$exp got=$got"; fail=1; fi
}
check e4b1a431cb2d8da46e5c5c910b02a7aa9169a5c32aa3d2ab6fd6c4e1b5240f54 src/xrpld/app/tx/apply.h
check 26b192c6ba78f47c2061f559781f8cfe33c6d165a4761e43ca13d588a7447abd src/xrpld/app/tx/applySteps.h
check dd4f8a3109e818ce5c68e012ee2047ea1c3dba27742317547749c0eb3ef7f071 src/xrpld/app/tx/detail/apply.cpp
check 0f1c540a5577263fe6e1e968d2b0b7150902e90daf43aaa66824953ba51d1413 src/xrpld/app/tx/detail/applySteps.cpp
check 10374215f34550850d062e6bfbab102ffa1b5060834918094a6f4c7b5d53717e src/xrpld/app/tx/detail/Transactor.h
check f68aed0f1eb6e592100bfcf3a7e5ef4e28c1e77ddc5cdcdc4dc3a7502fd625f4 src/xrpld/app/tx/detail/Transactor.cpp
check 241631146bf1f4fc5547b5b3833639da773709e463bb56b4db7776d9c2873e31 src/xrpld/app/tx/detail/ApplyContext.h
check c5042eea2eaeb4b0585759caf263dc9065cef8df2988f6df190cab7b6fde13cd src/xrpld/app/tx/detail/ApplyContext.cpp
echo "PIN_COMMIT 0085a1ff885d6a446369cf73a4430f75af22be55"
if [ "$fail" -ne 0 ]; then echo "PIN FAIL"; exit 1; fi
echo "PIN PASS"
