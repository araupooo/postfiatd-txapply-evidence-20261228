# Transaction application pipeline — technical report

Pinned upstream commit: `0085a1ff885d6a446369cf73a4430f75af22be55` (read-only local checkout; line numbers from
`grep -n` on that checkout). Upstream was not executed.

## Pipeline shape

`apply` is the canonical entry point (`src/xrpld/app/tx/apply.h:123`,
declared :82-:130): it rolls validation and application into one call, and
the manual order is `preflight -> preclaim -> doApply`, each result feeding
the next (:87-:94). The `preflight` result may be cached and reused
asynchronously, but `preclaim` and `doApply` must run in the same thread
with the same view (:92-:94). `apply` does not throw (:96); on open ledgers
exceptions become `tefEXCEPTION`, on closed ledgers the transactor attempts
to charge only a fee and returns `tecFAILED_PROCESSING` (:98-:101), making
a best effort to at least claim a fee on a closed ledger (:107-:110).
`Validity` (`SigBad`/`SigGoodOnly`/`Valid`, :41-:48) and `checkValidity`
(:63) gate signature plus local checks before application, with cached
results (:55-:56); `forceValidity` (:79) can only raise validity and never
override a cached-bad result (:74-:75).

The implementation (`detail/apply.cpp`) composes the steps directly:
`doApply(preclaim(preflightChecks(), app, view), app, view)` (:145-:153),
with the plain overload preflighting from `view.rules()` (:154-:166) and a
batch overload carrying `parentBatchId` (:167-:180). Batch inner
transactions apply into a per-transaction view with `tapBATCH` and are
merged into the whole-batch view only when applied with `tes`/`tec`
(:182-:245); `tfAllOrNothing` aborts on first failure, `tfUntilFailure`
stops, `tfOnlyOne` stops after first success (:228-:238).
`applyTransaction` (:247-:302) sets `tapRETRY` when retry is assured
(:255-:256), maps applied to `Success`, `tef`/`tem`/`tel` to `Fail`, and
everything else to `Retry` (:266-:296), catching exceptions as `Fail`
(:297-:301). `ApplyTransactionResult` is declared at `apply.h:135-:143`.

## Preflight and consequences

`preflight` (`applySteps.h:266`, impl `detail/applySteps.cpp:335-:375`)
checks validity constraints that do not require a ledger
(`applySteps.h:248-:264`); exceptions return `tefEXCEPTION` with a
consequences object built from the transaction (:346-:353).
`invoke_preflight` (`detail/applySteps.cpp:146-:170`) dispatches on
transaction type and pairs the `NotTEC` result with consequences only on
`tesSUCCESS`, otherwise `TxConsequences{tec}` (:152-:157). Consequences
come from the transactor's factory kind — `Normal`, `Blocker`, or `Custom`
(`Transactor.h:157`; helpers `detail/applySteps.cpp:118-:144`).

`TxConsequences` (`applySteps.h:57-:154`) describes maximum consumption:
category `normal` vs `blocker` (affects later fee claiming, e.g.
`SetRegularKey`, :62-:70), `fee_`, `potentialSpend_` excluding the fee
(:74-:77), sequence proxy, and `sequencesConsumed_`; `followingSeq()`
advances by the consumed count (:145-:153). Constructors
(`detail/applySteps.cpp:271-:310`): a failed preflight yields all-zero
consequences and asserts the result is not `tesSUCCESS` (:271-:281); the
plain constructor takes a non-negative native fee or zero, zero potential
spend, and consumes one sequence for sequence-based (non-ticket)
transactions (:283-:292); blocker, potential-spend, and
sequences-consumed variants override one field each (:294-:310).
`PreflightResult` (`applySteps.h:162-:198`) carries const tx, optional
parent batch id, rules, consequences, flags, journal, and `NotTEC` ter,
with copy assignment deleted so results cannot be faked by assignment.

Per-transactor preflight (`Transactor.h:137-:476`) runs `preflight1`
(account/fee sanity plus flag mask), the type's own `preflight`,
`preflight2` (signature), then `preflightSigValidated`
(`Transactor.h:412-:435`, after feature/extra-feature gates returning `temDISABLED`); amendments and flags are not checked inside
type preflight (:223-:226). Implementations: `preflight0`
(`Transactor.cpp:45`), `preflight1` (:164, rejecting bad account, excluded
sender/destination, invalid fee, bad signing key), `preflight2` (:247,
bad signature), `checkPermission` (:315).

## Preclaim and fee claiming

`preclaim` (`applySteps.h:312`, impl `detail/applySteps.cpp:376-:430`)
determines whether the transaction is likely to claim a fee — `tes` or
`tec` both claim (:288-:294). If the view rules differ from the preflight
rules it re-runs preflight under the view rules first (:382-:411); a
non-`tesSUCCESS` preflight result short-circuits (:420-:421); exceptions
become `tefEXCEPTION` (:424-:429). `PreclaimResult`
(`applySteps.h:208-:246`) computes `likelyToClaimFee` as
`ter == tesSUCCESS || isTecClaimHardFail(ter, flags)` (:238), where a hard
fail is a `tec` claim without `tapRETRY` (:44-:51).

`invoke_preclaim` (`detail/applySteps.cpp:172-:245`) is split at the
signature check: everything up to and including `checkSign` must return
`NotTEC`, because a `tec` there would charge a fee before the signature
is verified (:182-:188). Order for a non-zero account: `checkSeqProxy`,
`checkPriorTxAndLastLedger`, `checkSign` (:195-:211), then `checkFee`
with `calculateBaseFee` (:212-:216), then `checkPermission` (:218-:221),
then the type's own `preclaim` (:224). `checkSeqProxy`
(`Transactor.cpp:480`) returns `terNO_ACCOUNT`, `terPRE_SEQ`/`tefPAST_SEQ`,
or ticket results `terPRE_TICKET`/`tefNO_TICKET`;
`checkPriorTxAndLastLedger` (:552) returns `tefWRONG_PRIOR`/`tefMAX_LEDGER`.

`calculateBaseFee` (`Transactor.cpp:331-:348`) is the ledger base fee plus
one base fee per multisigner; `minimumFee` (:370) load-scales it unless
`tapUNLIMITED`. `checkFee` (:380-:443): non-native or negative fee is
`temBAD_FEE`; batch inner transactions must pay zero fee (:391-:398); the
minimum is enforced only on an open ledger (`telINSUF_FEE_P`, :405-:419);
zero fee passes (:421-:422); the payer is the delegate when present
(:424-:426); missing payer is `terNO_ACCOUNT`; balance below fee is
`tecINSUFF_FEE` on a closed ledger with non-zero balance, else
`terINSUF_FEE_B` (:433-:442). `payFee` (:445-:478) deducts from the
delegate account or from the source balance before `doApply` runs.

## doApply and the transactor

`doApply` (`applySteps.h:367`, impl `detail/applySteps.cpp:449-:478`)
rejects a view-sequence mismatch with `tefEXCEPTION` (:452-:457), returns
the preclaim result unapplied when not likely to claim a fee (:460-:461),
and otherwise builds an `ApplyContext` with the calculated base fee and
dispatches by transaction type (:462-:472). `ApplyContext`
(`detail/ApplyContext.h:36`, impl `detail/ApplyContext.cpp`) holds the
preclaim result and base fee (:73-:74) and provides `discard()` (:111),
`apply(TER)` returning metadata (:114), `size()`, and `visit()` over
changed entries (:117-:128).

`Transactor::apply` (`Transactor.cpp:671-:705`) consumes the sequence
proxy (or deletes the ticket, `consumeSeqProxy` :582, `ticketDelete`
:601), pays the fee, records `AccountTxnID`, then calls the type's
`doApply()` — so sequence and fee are consumed before type logic runs.
`Transactor::operator()` (:1213-:1435) runs `apply()` only when the
preclaim result is `tesSUCCESS` (:1252-:1254); a `tec` preclaim goes
straight to fee claiming. Oversize metadata becomes `tecOVERSIZE`
(:1268-:1269). A `tec` under `tapFAIL_HARD` discards everything and is not
applied (:1271-:1277). Otherwise a hard-fail `tec` (including
`tecOVERSIZE`/`tecKILLED`/`tecINCOMPLETE`/`tecEXPIRED`) resets the context
via `reset(fee)` (:1151-:1204): tentative changes are discarded, the fee
(capped at payer balance) is charged, and the sequence/ticket is consumed
again, so only fee plus sequence persist; selected deleted offers, trust
lines, NFToken offers, and credentials may be re-removed after reset.
Invariant checking runs on applied transactions; `tecINVARIANT_FAILED`
resets and claims fee only, then re-checks invariants
(:1377-:1403). When applied, a negative fee throws, the fee is destroyed
in the ledger header only on a closed ledger (`destroyXRP`, :1413-:1422),
and metadata is produced by `ctx_.apply(result)`; `tapDRY_RUN` forces
`applied = false` (:1426-:1429). The returned `ApplyResult`
(`applySteps.h:32-:42`) is `{ter, applied, optional metadata}`.

## Synthetic harness

`harness/model.py` is a standard-library synthetic model; it does not
execute postfiatd. It checks preflight static gates, consequences
(normal/blocker/custom/ticket/failed-preflight), base/minimum fee scaling,
preclaim ordering and the pre-signature `NotTEC` gate, sequence/ticket/
prior/last-ledger results, `checkFee` open/closed/batch/delegate cases,
the `likelyToClaimFee` gate, fee claiming on `tes`/`tec`/invariant
failure, closed-ledger fee destruction, dry-run, ticket consumption,
delegate payment, and `applyTransaction` Success/Fail/Retry mapping.
Unedited output: `logs/harness.log` and `logs/harness.json`, each check
printing a full 64-hex SHA-256 digest.

## Pinned files

| Path | Lines | SHA-256 |
|---|---:|---|
| `src/xrpld/app/tx/apply.h` | 162 | `e4b1a431cb2d8da46e5c5c910b02a7aa9169a5c32aa3d2ab6fd6c4e1b5240f54` |
| `src/xrpld/app/tx/applySteps.h` | 371 | `26b192c6ba78f47c2061f559781f8cfe33c6d165a4761e43ca13d588a7447abd` |
| `src/xrpld/app/tx/detail/apply.cpp` | 304 | `dd4f8a3109e818ce5c68e012ee2047ea1c3dba27742317547749c0eb3ef7f071` |
| `src/xrpld/app/tx/detail/applySteps.cpp` | 480 | `0f1c540a5577263fe6e1e968d2b0b7150902e90daf43aaa66824953ba51d1413` |
| `src/xrpld/app/tx/detail/Transactor.h` | 476 | `10374215f34550850d062e6bfbab102ffa1b5060834918094a6f4c7b5d53717e` |
| `src/xrpld/app/tx/detail/Transactor.cpp` | 1437 | `f68aed0f1eb6e592100bfcf3a7e5ef4e28c1e77ddc5cdcdc4dc3a7502fd625f4` |
| `src/xrpld/app/tx/detail/ApplyContext.h` | 164 | `241631146bf1f4fc5547b5b3833639da773709e463bb56b4db7776d9c2873e31` |
| `src/xrpld/app/tx/detail/ApplyContext.cpp` | 163 | `c5042eea2eaeb4b0585759caf263dc9065cef8df2988f6df190cab7b6fde13cd` |
