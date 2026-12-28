#!/usr/bin/env python3
"""Synthetic stdlib model of the transaction application pipeline.

This does NOT execute postfiatd and does not import upstream code. It models
preflight / preclaim / doApply ordering, TxConsequences, fee claiming
(tes/tec/reset), sequence consumption, and applyTransaction retry mapping
with deterministic synthetic data.
"""
import hashlib, json, sys
from dataclasses import dataclass, field, replace

def H(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()

# TER classes (synthetic tokens mirroring upstream prefixes)
def is_tes(t): return t=="tesSUCCESS"
def is_tec(t): return t.startswith("tec")
def is_tef(t): return t.startswith("tef")
def is_tem(t): return t.startswith("tem")
def is_tel(t): return t.startswith("tel")
def is_ter(t): return t.startswith("ter")
TAP_RETRY=0x01; TAP_FAIL_HARD=0x02; TAP_DRY_RUN=0x04; TAP_BATCH=0x08; TAP_UNLIMITED=0x10

def is_tec_claim_hard_fail(ter,flags):
    return is_tec(ter) and not (flags & TAP_RETRY)

@dataclass
class Tx:
    account:str="alice"; seq:int=5; fee:int=10; flags:int=0
    signers:int=0; ticket:object=None; last_ledger:object=None
    prior_tx:object=None; delegate:object=None; kind:str="payment"
    potential_spend:int=0; sequences:int=1; blocker:bool=False
    sig_ok:bool=True; preflight_ter:str="tesSUCCESS"; preclaim_ter:str="tesSUCCESS"
    doapply_ter:str="tesSUCCESS"; permission_ok:bool=True
    def digest(self): return H("tx",self.account,self.seq,self.fee,self.kind,self.signers)

@dataclass
class Consequences:
    is_blocker:bool=False; fee:int=0; potential_spend:int=0
    seq:int=0; sequences_consumed:int=0
    def following_seq(self): return self.seq+self.sequences_consumed

def consequences(tx, preflight_ter):
    # TxConsequences(NotTEC) on preflight failure: all zero.
    if not is_tes(preflight_ter):
        return Consequences()
    fee=tx.fee if tx.fee>=0 else 0
    seq_consumed=0 if tx.ticket is not None else tx.sequences
    return Consequences(is_blocker=tx.blocker,fee=fee,
        potential_spend=tx.potential_spend,seq=tx.seq,
        sequences_consumed=seq_consumed)

@dataclass
class Account:
    balance:int=1000; seq:int=5; tickets:set=field(default_factory=set)
    last_tx:object=None

@dataclass
class View:
    seq:int=100; open_ledger:bool=True; base_fee:int=10; load_mult:int=1
    accounts:dict=field(default_factory=dict); destroyed:int=0
    def acct(self,name): return self.accounts.get(name)

def calculate_base_fee(view,tx):
    # base + one base per multisigner
    return view.base_fee + tx.signers*view.base_fee

def minimum_fee(view,tx,flags):
    if flags & TAP_UNLIMITED: return calculate_base_fee(view,tx)
    return calculate_base_fee(view,tx)*view.load_mult

def preflight(tx,flags=0):
    # Static checks only: no ledger view consulted.
    if tx.account in ("",None): return "temBAD_ACCOUNT"
    if tx.fee<0: return "temBAD_FEE"
    if tx.kind=="unknown": return "temUNKNOWN"
    if tx.preflight_ter!="tesSUCCESS": return tx.preflight_ter
    return "tesSUCCESS"

def check_seq_proxy(view,tx):
    a=view.acct(tx.account)
    if a is None: return "terNO_ACCOUNT"
    if tx.ticket is not None:
        if tx.seq not in (0,None) and tx.seq!=0: pass
        if tx.ticket not in a.tickets:
            # ticket ahead of account seq may appear later vs past
            return "terPRE_TICKET" if tx.ticket>a.seq else "tefNO_TICKET"
        return "tesSUCCESS"
    if tx.seq>a.seq: return "terPRE_SEQ"
    if tx.seq<a.seq: return "tefPAST_SEQ"
    return "tesSUCCESS"

def check_prior_and_last(view,tx):
    a=view.acct(tx.account)
    if a is None: return "terNO_ACCOUNT"
    if tx.prior_tx is not None and tx.prior_tx!=a.last_tx: return "tefWRONG_PRIOR"
    if tx.last_ledger is not None and view.seq>tx.last_ledger: return "tefMAX_LEDGER"
    return "tesSUCCESS"

def check_sign(view,tx):
    return "tesSUCCESS" if tx.sig_ok else "tefBAD_AUTH"

def check_fee(view,tx,flags):
    if flags & TAP_BATCH:
        return "tesSUCCESS" if tx.fee==0 else "temBAD_FEE"
    if tx.fee<0: return "temBAD_FEE"
    if view.open_ledger:
        if tx.fee < minimum_fee(view,tx,flags): return "telINSUF_FEE_P"
    if tx.fee==0: return "tesSUCCESS"
    payer=tx.delegate or tx.account
    a=view.acct(payer)
    if a is None: return "terNO_ACCOUNT"
    if a.balance < tx.fee:
        if a.balance>0 and not view.open_ledger: return "tecINSUFF_FEE"
        return "terINSUF_FEE_B"
    return "tesSUCCESS"

def preclaim(view,tx,flags=0,pf="tesSUCCESS",trace=None):
    if pf!="tesSUCCESS": return pf
    if tx.account:
        # Pre-signature section returns NotTEC only, in this order.
        for name,fn in (("checkSeqProxy",lambda:check_seq_proxy(view,tx)),
                        ("checkPriorTxAndLastLedger",lambda:check_prior_and_last(view,tx)),
                        ("checkSign",lambda:check_sign(view,tx))):
            if trace is not None: trace.append(name)
            r=fn()
            if r!="tesSUCCESS": return r
        if trace is not None: trace.append("checkFee")
        r=check_fee(view,tx,flags)
        if r!="tesSUCCESS": return r
        if trace is not None: trace.append("checkPermission")
        if not tx.permission_ok: return "tefNO_PERMISSION"
    if trace is not None: trace.append("preclaim")
    return tx.preclaim_ter

def likely_to_claim_fee(ter,flags):
    return is_tes(ter) or is_tec_claim_hard_fail(ter,flags)

@dataclass
class Result:
    ter:str; applied:bool; fee_charged:int=0; state_changed:bool=False
    metadata:bool=False

def reset_claim_fee(view,tx,fee):
    """Discard tentative changes; charge fee (capped at balance) + consume seq."""
    payer_name=tx.delegate or tx.account
    payer=view.acct(payer_name); acct=view.acct(tx.account)
    if acct is None or payer is None: return ("tefINTERNAL",0)
    charged=min(fee,payer.balance)
    payer.balance-=charged
    if tx.ticket is not None: acct.tickets.discard(tx.ticket)
    else: acct.seq+=tx.sequences
    acct.last_tx=tx.digest()
    return ("tesSUCCESS",charged)

def do_apply(view,tx,preclaim_ter,flags=0,view_seq_at_preclaim=None,
             invariant_ok=True,oversize=False):
    if view_seq_at_preclaim is not None and view_seq_at_preclaim!=view.seq:
        return Result("tefEXCEPTION",False)
    if not likely_to_claim_fee(preclaim_ter,flags):
        return Result(preclaim_ter,False)
    # Transactor::operator(): apply() only when preclaim is tesSUCCESS;
    # a tec preclaim goes straight to the fee-claim reset path.
    result=preclaim_ter; fee=tx.fee; applied=is_tes(result)
    state_changed=False
    if is_tes(result):
        acct=view.acct(tx.account)
        if acct is None and tx.account: return Result("tefINTERNAL",False)
        # consumeSeqProxy + payFee happen before doApply()
        if acct is not None:
            if tx.ticket is not None: acct.tickets.discard(tx.ticket)
            else: acct.seq+=tx.sequences
            payer=view.acct(tx.delegate or tx.account)
            payer.balance-=fee; acct.last_tx=tx.digest()
        result=tx.doapply_ter; state_changed=True
        if oversize: result="tecOVERSIZE"
        applied=is_tes(result)
    if is_tec(result) and (flags & TAP_FAIL_HARD):
        # discard everything, restore seq/balance snapshot handled by caller model:
        return Result(result,False,0,False,False)
    if is_tec(result) and is_tec_claim_hard_fail(result,flags):
        # reset(): tentative state discarded, only fee+seq persist.
        # Undo the tentative payFee/seq from apply() first (synthetic discard).
        if state_changed:
            acct=view.acct(tx.account); payer=view.acct(tx.delegate or tx.account)
            payer.balance+=fee
            if tx.ticket is not None: acct.tickets.add(tx.ticket)
            else: acct.seq-=tx.sequences
        r,charged=reset_claim_fee(view,tx,fee)
        if not is_tes(r): result=r
        fee=charged; applied=is_tec(result); state_changed=False
    if applied and not invariant_ok:
        # tecINVARIANT_FAILED: reset and claim fee only.
        result="tecINVARIANT_FAILED"
        if state_changed:
            acct=view.acct(tx.account); payer=view.acct(tx.delegate or tx.account)
            payer.balance+=fee
            if tx.ticket is not None: acct.tickets.add(tx.ticket)
            else: acct.seq-=tx.sequences
        r,charged=reset_claim_fee(view,tx,fee)
        fee=charged; applied=is_tec(result); state_changed=False
    metadata=False
    if applied:
        if fee<0: raise ValueError("negative fee")
        if not view.open_ledger and fee!=0: view.destroyed+=fee
        metadata=True
    if flags & TAP_DRY_RUN: applied=False
    return Result(result,applied,fee if applied else 0,state_changed and applied,metadata)

def apply_tx(view,tx,flags=0,**kw):
    pf=preflight(tx,flags)
    pc=preclaim(view,tx,flags,pf)
    return do_apply(view,tx,pc,flags,view_seq_at_preclaim=view.seq,**kw)

def apply_transaction(view,tx,retry_assured=False,flags=0,**kw):
    if retry_assured: flags|=TAP_RETRY
    r=apply_tx(view,tx,flags,**kw)
    if r.applied: return ("Success",r)
    if is_tef(r.ter) or is_tem(r.ter) or is_tel(r.ter): return ("Fail",r)
    return ("Retry",r)

def fresh(balance=1000,seq=5,open_ledger=True,base_fee=10,load_mult=1):
    v=View(open_ledger=open_ledger,base_fee=base_fee,load_mult=load_mult)
    v.accounts["alice"]=Account(balance=balance,seq=seq,tickets={7,9})
    v.accounts["delegate"]=Account(balance=500,seq=1)
    return v

def main():
    checks=[]
    def ck(name,cond,detail=""):
        digest=H(name,bool(cond),detail)
        checks.append({"name":name,"passed":bool(cond),"digest":digest,"detail":str(detail)})
        print(f"{'PASS' if cond else 'FAIL'} {name} sha256={digest}")
    # Preflight (static, no ledger)
    ck("preflight_ok",preflight(Tx())=="tesSUCCESS")
    ck("preflight_negative_fee",preflight(Tx(fee=-1))=="temBAD_FEE")
    ck("preflight_bad_account",preflight(Tx(account=""))=="temBAD_ACCOUNT")
    ck("preflight_unknown_type",preflight(Tx(kind="unknown"))=="temUNKNOWN")
    ck("preflight_type_specific",preflight(Tx(preflight_ter="temMALFORMED"))=="temMALFORMED")
    # Consequences
    c=consequences(Tx(fee=10,potential_spend=250), "tesSUCCESS")
    ck("consequences_normal_fee",c.fee==10 and not c.is_blocker)
    ck("consequences_potential_spend_excludes_fee",c.potential_spend==250)
    ck("consequences_seq_consumed_one",c.sequences_consumed==1 and c.following_seq()==6)
    ck("consequences_blocker",consequences(Tx(blocker=True),"tesSUCCESS").is_blocker)
    ck("consequences_custom_sequences",consequences(Tx(sequences=3),"tesSUCCESS").following_seq()==8)
    ck("consequences_ticket_consumes_no_seq",consequences(Tx(ticket=7),"tesSUCCESS").sequences_consumed==0)
    cf=consequences(Tx(),"temMALFORMED")
    ck("consequences_failed_preflight_zero",cf.fee==0 and cf.potential_spend==0 and cf.sequences_consumed==0)
    # Base fee / minimum fee
    v=fresh()
    ck("base_fee_plain",calculate_base_fee(v,Tx())==10)
    ck("base_fee_multisigners",calculate_base_fee(v,Tx(signers=2))==30)
    ck("minimum_fee_load_scaled",minimum_fee(fresh(load_mult=3),Tx(),0)==30)
    ck("minimum_fee_unlimited_unscaled",minimum_fee(fresh(load_mult=3),Tx(),TAP_UNLIMITED)==10)
    # Preclaim ordering + pre-signature gate
    trace=[]; preclaim(fresh(),Tx(),0,"tesSUCCESS",trace)
    ck("preclaim_order",trace==["checkSeqProxy","checkPriorTxAndLastLedger","checkSign","checkFee","checkPermission","preclaim"],trace)
    ck("preclaim_skips_when_preflight_failed",preclaim(fresh(),Tx(),0,"temMALFORMED")=="temMALFORMED")
    ck("preclaim_past_seq_before_sign",preclaim(fresh(),Tx(seq=4,sig_ok=False))=="tefPAST_SEQ")
    ck("preclaim_future_seq_retryable",preclaim(fresh(),Tx(seq=6))=="terPRE_SEQ")
    ck("preclaim_bad_sign_not_tec",preclaim(fresh(),Tx(sig_ok=False))=="tefBAD_AUTH" and not is_tec("tefBAD_AUTH"))
    ck("preclaim_wrong_prior",preclaim(fresh(),Tx(prior_tx="x"))=="tefWRONG_PRIOR")
    ck("preclaim_last_ledger_passed",preclaim(fresh(),Tx(last_ledger=99))=="tefMAX_LEDGER")
    ck("preclaim_no_account",preclaim(fresh(),Tx(account="ghost"))=="terNO_ACCOUNT")
    ck("preclaim_ticket_ok",preclaim(fresh(),Tx(ticket=7,seq=0))=="tesSUCCESS")
    ck("preclaim_ticket_missing_future",preclaim(fresh(),Tx(ticket=12,seq=0))=="terPRE_TICKET")
    # checkFee
    ck("checkfee_insufficient_open",check_fee(fresh(),Tx(fee=9),0)=="telINSUF_FEE_P")
    ck("checkfee_exact_minimum",check_fee(fresh(),Tx(fee=10),0)=="tesSUCCESS")
    ck("checkfee_closed_skips_minimum",check_fee(fresh(open_ledger=False),Tx(fee=1),0)=="tesSUCCESS")
    ck("checkfee_zero_ok",check_fee(fresh(open_ledger=False),Tx(fee=0),0)=="tesSUCCESS")
    ck("checkfee_balance_below_fee_open",check_fee(fresh(balance=5,open_ledger=False),Tx(fee=10),0)=="tecINSUFF_FEE")
    ck("checkfee_batch_inner_zero",check_fee(fresh(),Tx(fee=0),TAP_BATCH)=="tesSUCCESS")
    ck("checkfee_batch_inner_nonzero_rejected",check_fee(fresh(),Tx(fee=10),TAP_BATCH)=="temBAD_FEE")
    ck("checkfee_delegate_payer",check_fee(fresh(balance=0),Tx(fee=10,delegate="delegate"),0)=="tesSUCCESS")
    ck("preclaim_permission_after_fee",preclaim(fresh(),Tx(permission_ok=False))=="tefNO_PERMISSION")
    ck("preclaim_type_specific_tec",preclaim(fresh(),Tx(preclaim_ter="tecPATH_DRY"))=="tecPATH_DRY")
    # likelyToClaimFee gate
    ck("likely_tes",likely_to_claim_fee("tesSUCCESS",0))
    ck("likely_tec_hard",likely_to_claim_fee("tecPATH_DRY",0))
    ck("likely_tec_retry_not_hard",not likely_to_claim_fee("tecPATH_DRY",TAP_RETRY))
    ck("likely_ter_false",not likely_to_claim_fee("terPRE_SEQ",0))
    # doApply / fee claiming
    v=fresh(); r=apply_tx(v,Tx())
    ck("apply_success_applied",r.ter=="tesSUCCESS" and r.applied and r.metadata)
    ck("apply_success_fee_and_seq",v.accounts["alice"].balance==990 and v.accounts["alice"].seq==6)
    ck("apply_success_open_no_destroy",v.destroyed==0)
    v=fresh(open_ledger=False); r=apply_tx(v,Tx())
    ck("apply_closed_destroys_fee",r.applied and v.destroyed==10)
    v=fresh(); r=apply_tx(v,Tx(doapply_ter="tecPATH_DRY"))
    ck("apply_tec_claims_fee_only",r.applied and not r.state_changed and v.accounts["alice"].balance==990 and v.accounts["alice"].seq==6)
    v=fresh(); r=apply_tx(v,Tx(preclaim_ter="tecPATH_DRY"))
    ck("apply_preclaim_tec_claims_fee",r.applied and v.accounts["alice"].balance==990 and v.accounts["alice"].seq==6)
    v=fresh(); r=apply_tx(v,Tx(seq=6))
    ck("apply_ter_not_applied_no_fee",not r.applied and v.accounts["alice"].balance==1000 and v.accounts["alice"].seq==5)
    v=fresh(); r=do_apply(v,Tx(),"tesSUCCESS",0,view_seq_at_preclaim=99)
    ck("doapply_view_seq_mismatch_exception",r.ter=="tefEXCEPTION" and not r.applied)
    v=fresh(); r=apply_tx(v,Tx(doapply_ter="tecOVERSIZE"),oversize=False)
    ck("apply_oversize_tec_fee_claim",r.ter=="tecOVERSIZE" and r.applied and v.accounts["alice"].balance==990)
    v=fresh(); r=apply_tx(v,Tx(),invariant_ok=False)
    ck("apply_invariant_fail_fee_only",r.ter=="tecINVARIANT_FAILED" and r.applied and not r.state_changed and v.accounts["alice"].balance==990)
    v=fresh(); r=apply_tx(v,Tx(),flags=TAP_DRY_RUN)
    ck("apply_dry_run_not_applied",not r.applied)
    v=fresh(); r=apply_tx(v,Tx(ticket=7,seq=0))
    ck("apply_ticket_consumed_seq_unchanged",r.applied and 7 not in v.accounts["alice"].tickets and v.accounts["alice"].seq==5)
    v=fresh(); r=apply_tx(v,Tx(delegate="delegate"))
    ck("apply_delegate_pays_fee",r.applied and v.accounts["delegate"].balance==490 and v.accounts["alice"].balance==1000)
    # applyTransaction mapping
    ck("applytxn_success",apply_transaction(fresh(),Tx())[0]=="Success")
    ck("applytxn_tef_fail",apply_transaction(fresh(),Tx(seq=4))[0]=="Fail")
    ck("applytxn_tem_fail",apply_transaction(fresh(),Tx(fee=-1))[0]=="Fail")
    ck("applytxn_tel_fail",apply_transaction(fresh(),Tx(fee=9))[0]=="Fail")
    ck("applytxn_ter_retry",apply_transaction(fresh(),Tx(seq=6))[0]=="Retry")
    ck("applytxn_retry_assured_tec_retries",apply_transaction(fresh(),Tx(preclaim_ter="tecPATH_DRY"),retry_assured=True)[0]=="Retry")
    passed=sum(c["passed"] for c in checks); total=len(checks)
    tip=H("txapply-tip",passed,total)
    summary={"synthetic":True,"executes_postfiatd":False,"passed":passed,"total":total,
             "checks":checks,"tip_hash":tip}
    print(f"SUMMARY passed={passed} total={total} synthetic=true executes_postfiatd=false")
    print("TIP_SHA256="+tip)
    if "--json" in sys.argv:
        print(json.dumps(summary,indent=2,sort_keys=True))
    return 0 if passed==total else 1
if __name__=="__main__": raise SystemExit(main())
