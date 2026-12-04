"""HP original-PDF recovery controller: a genuine next-task execution loop.

One scheduled invocation does at most one subchapter's repair + subsequent
narration/TTS/video. Repeated invocations continue through the queue.
Guard all old ambiguous Gemini slide Sends: never replay slides requests.
Staged source-derived content is strictly audited and does not overwrite
a valid existing deck or figure. Long jobs own a process until they finish;
each restart loads the durable receipts. Persistent Windows schedule
belongs to HP, not a ChatGPT conversation.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import psutil

from .source_pdf_safe_excerpt_deck_v1 import (
    render_source_deck,sha,scoped_source_figure_captions,source_sentences,
    original_equation_regions,verify_source_equation_crops,
)
from .source_caption_figure_chain_v1 import (
    verify_figure_crops,verify_rendered_pdf_source_figures,
)
from .runner import valid,slide_pages,completed_lecture
from .hp_source_figure_handoff_repair_v1 import (
    reconcile_source_figure_handoff,confirmed_presend_manifest_failure,
)
from .hp_saved_narration_guard_v1 import verify_rejected_saved_narration

ROOT=Path(r"G:\My Drive\Serway\Serway_1_7")
CAM=ROOT/".microgen_ch17_latest_hp_campaign_20261201"
REPO=Path(r"C:\Users\tlyoo\AppData\Local\Microvid\MicroGen_AI_Web_Serway_CH1_7_latest_56b3c82_20261201")
CLAIMS=Path.home()/"AppData"/"Local"/"Microvid"/"slide_send_claims"
JOBS=ROOT/".microgen_ch1_7_coordination"/"autonomous_hp_full_pipeline_v2.json"
PY=Path(r"C:\Users\tlyoo\miniforge3\envs\microgen_ai\python.exe")
STATUS=CAM/"hp_long_horizon_source_recovery_v1_state.json"
LOCK=CAM/"latest_campaign_task.lock"  # One shared HP campaign lock; never overlap source and provider schedulers.
REPORT=CAM/"hp_long_horizon_source_recovery_v1_history.jsonl"
ARTIFACTS=CAM/"source_bound_auto_recovery_v1"
POLICY={
 "2.1":("position","displacement","distance","average velocity","average speed"),
 "2.8":("free","fall","gravity"),
 "2.9":("kinematic","calculus"),
 "3.1":("coordinate","position"),
 "3.4":("component","vector","unit"),
 "5.2":("inertia","first law"),
 "5.4":("force","acceleration","mass"),
 "5.5":("gravitational","weight"),
 "5.6":("third law","force"),
 "5.7":("newton","second law"),
 "6.3":("accelerated","frame"),
 "6.4":("resistive","force"),
 "7.3":("scalar product","vector"),
 "7.4":("varying force","work"),
 "7.9":("energy","equilibrium"),
}

def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def cmdgit(*args,timeout=60):
 proc=subprocess.run(["git","-C",str(REPO),*args],
    stdout=subprocess.PIPE,stderr=subprocess.PIPE,
    text=True,encoding="utf8",errors="replace",timeout=timeout)
 if proc.returncode:raise RuntimeError("git: "+(proc.stderr or proc.stdout)[-350:])
 return proc.stdout.strip()

def worker_alive():
 active=[]
 for pr in psutil.process_iter(["pid","name"]):
  try:
   if pr.pid==os.getpid() or "python" not in (pr.name() or "").lower():continue
   args=" ".join(pr.cmdline())
   if (("-m selenium_pipeline" in args and "Serway_1_7" in args)
       or "gen_script_selenium_v15.py" in args
       or "gen_slides_selenium_v11.py" in args):
    active.append({"pid":pr.pid,"command":args[:130]})
  except psutil.Error:continue
 return active

def persistent_write(path:Path,obj:dict):
 path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix(".pending")
 tmp.write_text(json.dumps(obj,indent=2),encoding="utf8")
 os.replace(tmp,path)

def note(event,key="",info=""):
 record={"utc":utc(),"event":event,"section":key,"details":str(info)[:700]}
 with REPORT.open("a",encoding="utf8") as f:f.write(json.dumps(record)+"\n")
 print("HP_LONG_HORIZON_RECOVERY",json.dumps(record),flush=True)

def previous_claims(source_sha:str)->list[dict]:
 result=[]
 for f in CLAIMS.glob("*/*.json"):
  try:
   obj=json.loads(f.read_text(encoding="utf8"))
  except (OSError,ValueError):
   raise RuntimeError("Invalid claim file: "+str(f))
  if obj.get("source_sha256")==source_sha:result.append(obj)
 return result


def _proof_required_figures(proof:dict)->list[str]:
 ids=proof.get("figure_ids")
 if (not isinstance(ids,list) or len(ids)!=len(set(ids))
       or not all(isinstance(value,str)
                  and re.fullmatch(r"\d{1,2}\.\d{1,3}",value)
                  for value in ids)
       or proof.get("source_figure_count")!=len(ids)):
  raise ValueError("Invalid subsection figure proof inventory")
 return ["Figure "+value+".png" for value in ids]


def validate_source_bound_stage(
        stage:Path,source:Path,key:str,proof:dict)->dict:
 """Revalidate old stage science against immutable source PDF geometry."""
 stage,source=Path(stage),Path(source)
 staged_source=stage/"source.pdf"
 expected=proof.get("source_sha256")
 if (not staged_source.is_file() or staged_source.is_symlink()
       or sha(staged_source)!=expected or sha(source)!=expected):
  raise ValueError("Staged original source PDF identity mismatch")
 actual_ids=[str(row["id"])
             for row in scoped_source_figure_captions(source,key)]
 required=_proof_required_figures(proof)
 if proof.get("figure_ids")!=actual_ids:
  raise ValueError(
      "Staged figures cross printed subsection boundary: expected "
      +repr(actual_ids)+", got "+repr(proof.get("figure_ids")))
 used_hashes=proof.get("used_statement_sha256")
 if (not isinstance(used_hashes,list)
       or proof.get("used_statement_count")!=len(used_hashes)
       or len(used_hashes)!=len(set(used_hashes))
       or not all(isinstance(value,str)
                  and re.fullmatch(r"[0-9a-f]{64}",value)
                  for value in used_hashes)):
  raise ValueError("Invalid subsection source statement proof inventory")
 eligible_hashes={hashlib.sha256(text.encode("utf8")).hexdigest()
                  for text,_ in source_sentences(source,key)}
 if not set(used_hashes)<=eligible_hashes:
  raise ValueError("Staged statements cross printed subsection boundary")
 equations=proof.get("original_equations")
 if (not isinstance(equations,list)
       or proof.get("source_equation_count")!=len(equations)):
  raise ValueError("Invalid subsection equation proof inventory")
 expected_equations=original_equation_regions(source,key)
 identity=lambda row:{field:row.get(field) for field in (
     "id","page","clip_bbox","filename")}
 if ([identity(row) for row in equations]
       !=[identity(row) for row in expected_equations]):
  raise ValueError("Staged equations cross printed subsection boundary")
 equation_evidence=verify_source_equation_crops(source,stage,equations)
 return {
   "status":"SOURCE_BOUND_STAGE_SCOPE_AND_CROPS_VERIFIED",
   "source_sha256":expected,"figure_ids":actual_ids,
   "required_figures":required,
   "equation_evidence":equation_evidence,
 }

def science_and_visual_gate(stage:Path,key:str)->dict:
 """Fail closed on contaminated source text, missing concepts or clipped PDF."""
 proof=json.loads((stage/"source_excerpt_deck_verification_v1.json").read_text())
 if proof["status"]!="ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED":raise ValueError("Candidate proof absent")
 if proof["slides"]!=18 or proof["delivery_status"]!="STAGED_ONLY_NOT_COMPLETED":
  raise ValueError("Candidate status invalid")
 if proof["source_figure_count"]<0 or proof["source_equation_count"]<0:
  raise ValueError("Incomplete source imagery")
 source_integrity=validate_source_bound_stage(
   stage,stage/"source.pdf",key,proof)
 if not valid("slides",stage) or slide_pages(stage)!=18:
  raise ValueError("Deck reader or page count failed")
 rendered=verify_rendered_pdf_source_figures(
   stage,required_figures=source_integrity["required_figures"])
 if rendered["status"] not in (
     "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
     "NO_REQUIRED_SOURCE_FIGURES"):
  raise ValueError("Original diagram lost in rendered PDF")
 if verify_figure_crops(stage)["status"] not in (
     "ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED","NO_PRINTED_FIGURES"):
  raise ValueError("Unverified printed source figures")
 import fitz
 with fitz.open(stage/"slides.pdf") as d:
  if len(d)!=18:raise ValueError("Rendered deck not 18 slides")
  complete="\n".join(p.get_text("text") for p in d)
  normalized=complete.lower()
  required=POLICY.get(key)
  if not required:
   raise ValueError("No source-specific concept QA policy, defer without unsafe automatic publication")
  missing=[concept for concept in required if concept.lower() not in normalized]
  if missing:raise ValueError("Curriculum concepts missing "+",".join(missing))
  if any(token in normalized for token in (
      "copyright 2019","all rights reserved","pitfall prevention",
      "source discussion 0/","quick quiz 2.1 which")):
   raise ValueError("Leaked source-page wrapper or textbook artefact")
  for i,page in enumerate(d):
   rect=page.rect
   blocks=[x for x in page.get_text("blocks")
           if str(x[4]).strip() and x[6]==0]
   for block in blocks:
    x0,y0,x1,y1=block[:4]
    if min(x0,y0)<-0.2 or x1>rect.x1+0.5 or y1>rect.y1+0.5:
     raise ValueError(f"Text outside slide on page {i+1}")
   if i>0 and len(page.get_text("text").strip())<35:
    raise ValueError(f"Nearly empty slide {i+1}")
  # Actual original PDF equation labels and crop SHA are retained; do not
  # hallucinate numerical formulas in text.
  if key=="2.1":
   ids=[r["id"] for r in proof.get("original_equations",[])]
   if not all(s in ids for s in ("2.1","2.2","2.3")):
    raise ValueError("Missing the three core source equations")
 return {"pedagogy_source_concepts":"PASS","original_figures":"PASS",
         "rendered_layout":"PASS","original_equations":proof["source_equation_count"],
         "source_statement_count":proof["used_statement_count"],
         "source_scope_and_crop_gate":source_integrity["status"],
         "full_lecture_production":"NOT_STARTED"}

def _jobs_by_key():
 obj=json.loads(JOBS.read_text(encoding="utf-8-sig"))["jobs"]
 return {k:obj[k] for k in sorted(obj,key=lambda v:tuple(int(s) for s in v.split(".")))}

def _allowed(key,job)->bool:
 source=ROOT/key.split(".")[0]/key/"source.pdf"
 work=source.parent/".microgen_work"
 if not source.is_file() or not (work/"source.pdf").is_file():return False
 if sha(source)!=job.get("source_sha256") or sha(work/"source.pdf")!=sha(source):
  return False
 try:
  status=verify_figure_crops(work)["status"]
  return status in ("ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED","NO_PRINTED_FIGURES")
 except (OSError,ValueError,RuntimeError):return False

def candidate_current(stage:Path,key:str,expected_source:str)->bool:
 if not stage.exists():return False
 path=stage/"source_excerpt_deck_verification_v1.json"
 if not path.is_file():return False
 data=json.loads(path.read_text(encoding="utf8"))
 return (data.get("source_sha256")==expected_source
     and data.get("subchapter")==key
     and data.get("slide_pdf_sha256")==sha(stage/"slides.pdf")
     and data.get("slide_tex_sha256")==sha(stage/"slides.tex"))


def candidate_stage_path(key:str,source_sha:str,code_sha:str)->Path:
 """Return the immutable stage identity used by the creating reservation."""
 if (not re.fullmatch(r"[1-7]\.\d{1,2}",key)
       or not re.fullmatch(r"[0-9a-f]{64}",source_sha)
       or not re.fullmatch(r"[0-9a-f]{40}",code_sha)):
  raise ValueError("Invalid source candidate stage identity")
 return ARTIFACTS/("stage_"+key.replace(".","_")+"_"
     +source_sha[:12]+"_"+code_sha[:12])


def promote_candidate(stage:Path,source:Path,key:str,science:dict):
 work=source.parent/".microgen_work"
 if (work/"slides.tex").exists() or (work/"slides.pdf").exists():
  raise RuntimeError("Never overwrite an existing, possibly valid deck")
 proof=json.loads((stage/"source_excerpt_deck_verification_v1.json").read_text("utf8"))
 assert sha(source)==proof["source_sha256"]
 source_integrity=validate_source_bound_stage(stage,source,key,proof)
 required_figures=source_integrity["required_figures"]
 equation_files=[]
 for equation in proof.get("original_equations",[]):
  name=equation["filename"]
  if Path(name).name!=name or not name.lower().endswith(".png"):
   raise ValueError("Unsafe equation image name")
  original=stage/name
  if not original.is_file() or sha(original)!=equation["sha256"]:
   raise ValueError("Source equation PNG SHA differs from original-PDF render")
  if (work/name).exists() or (source.parent/name).exists():
   raise RuntimeError("Never overwrite an existing source equation or graphic")
  equation_files.append(name)
 for filename in ("slides.tex","slides.pdf",*equation_files):
  tmp=work/("."+filename+".offline_safe_promote_pending")
  if tmp.exists():raise RuntimeError("Earlier uncertain pending promotion")
  shutil.copy2(stage/filename,tmp)
  assert sha(tmp)==sha(stage/filename)
  os.replace(tmp,work/filename)
 try:
  if not valid("slides",work) or slide_pages(work)!=18:
   raise RuntimeError("Promoted deck fails current reader")
  rendered=verify_rendered_pdf_source_figures(
    work,required_figures=required_figures)
  if rendered["status"] not in (
      "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
      "NO_REQUIRED_SOURCE_FIGURES"):
   raise RuntimeError("Promoted original source diagram chain fails")
 except Exception:
  for filename in ("slides.tex","slides.pdf",*equation_files):
   (work/filename).unlink(missing_ok=True)
  raise
 # The renderer's first preflight audits SOURCE FIGURE MANIFEST in the
 # published folder, not merely in .microgen_work. Publish exact original
 # figure crop PNGs and verified manifest before the slide PDF. Never rewrite
 # a present asset if its SHA differs; never bypass scientific/figure QA.
 reconcile_source_figure_handoff(
   work,source.parent,verify_rendered=False,
   required_figures=required_figures)
 for filename in ("slides.tex","slides.pdf",*equation_files):
  tmp=source.parent/("."+filename+".source_auto_publish_pending")
  if tmp.exists():raise RuntimeError("Unreconciled earlier publication")
  shutil.copy2(work/filename,tmp)
  assert sha(tmp)==sha(work/filename)
  os.replace(tmp,source.parent/filename)
 # Full second gate detects any final PDF handoff or source-photo mismatch.
 reconcile_source_figure_handoff(
   work,source.parent,verify_rendered=True,
   required_figures=required_figures)
 provenance={
  "method":"ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS",
  "source_sha256":proof["source_sha256"],
  "subchapter":key,"slides_pdf_sha256":proof["slide_pdf_sha256"],
  "slides_tex_sha256":proof["slide_tex_sha256"],
  "original_equations":proof.get("original_equations",[]),
  "source_academic_content":"source_pdf_literal_statements_not_rewritten",
  "scientific_check":science,
  "not_a_gemini_generated_slide_deck":True,
  "new_slide_requests":0,
  "stage":"slideshow_ready_for_narration_final_QA"}
 persistent_write(source.parent/"source_excerpt_lecture_provenance_v1.json",provenance)
 return provenance


def reconcile_reserved_stage_publication(
        stage:Path,source:Path,key:str,attempt:dict)->dict:
 """Finish only the local publication of an already reserved exact stage.

 A crash can occur after ``slides.*`` was copied to ``.microgen_work`` but
 before the same verified bytes and provenance reached the section folder.
 The reservation cannot be discarded: the provider outcome is still unknown.
 This path therefore publishes only byte-identical, source-gated artifacts and
 never calls the narration worker or claims lecture completion.
 """
 stage,source=Path(stage),Path(source)
 work=source.parent/".microgen_work"
 allowed=("RECOVERY_RESERVED_NO_REPLAY","BLOCKED_PUBLISH_AFTER_RESERVATION")
 if attempt.get("reserved") is not True or attempt.get("status") not in allowed:
  raise ValueError("No eligible reserved no-replay stage receipt")
 expected_source=attempt.get("source_sha256")
 if (not isinstance(expected_source,str) or len(expected_source)!=64
       or attempt.get("subchapter")!=key or sha(source)!=expected_source):
  raise ValueError("Reserved stage source identity mismatch")
 proof_path=stage/"source_excerpt_deck_verification_v1.json"
 if not proof_path.is_file() or proof_path.is_symlink():
  raise ValueError("Reserved stage proof absent")
 proof=json.loads(proof_path.read_text(encoding="utf8"))
 if (proof.get("status")!="ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED"
       or proof.get("delivery_status")!="STAGED_ONLY_NOT_COMPLETED"
       or proof.get("subchapter")!=key
       or proof.get("source_sha256")!=expected_source
       or proof.get("new_gemini_slide_requests")!=0):
  raise ValueError("Reserved candidate is not a verified stage-only deck")
 if not candidate_current(stage,key,expected_source):
  raise ValueError("Reserved candidate hashes are stale")
 source_integrity=validate_source_bound_stage(stage,source,key,proof)
 required_figures=source_integrity["required_figures"]
 science=science_and_visual_gate(stage,key)
 if science.get("full_lecture_production")!="NOT_STARTED":
  raise ValueError("Scientific gate no longer describes a staged-only deck")
 if (not (work/"source.pdf").is_file() or (work/"source.pdf").is_symlink()
       or sha(work/"source.pdf")!=expected_source):
  raise ValueError("Work source differs from reserved original PDF")

 assets=["slides.tex","slides.pdf"]
 for equation in proof.get("original_equations",[]):
  name=equation.get("filename")
  if (not isinstance(name,str) or Path(name).name!=name
       or not name.lower().endswith(".png")):
   raise ValueError("Unsafe reserved source equation name")
  if equation.get("source_sha256")!=expected_source:
   raise ValueError("Reserved equation is bound to another source")
  assets.append(name)
 if len(set(assets))!=len(assets):
  raise ValueError("Duplicate reserved publication asset")
 for name in assets:
  staged,working=stage/name,work/name
  if (not staged.is_file() or staged.is_symlink()
       or not working.is_file() or working.is_symlink()
       or sha(staged)!=sha(working)):
   raise ValueError("Work artifact differs from verified stage: "+name)
 if (sha(stage/"slides.pdf")!=proof.get("slide_pdf_sha256")
       or sha(stage/"slides.tex")!=proof.get("slide_tex_sha256")):
  raise ValueError("Reserved stage slide proof mismatch")
 for equation in proof.get("original_equations",[]):
  if sha(stage/equation["filename"])!=equation.get("sha256"):
   raise ValueError("Reserved source equation SHA mismatch")
 if verify_figure_crops(work)["status"] not in (
       "ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED","NO_PRINTED_FIGURES"):
  raise ValueError("Reserved work source figures are not verified")
 if verify_rendered_pdf_source_figures(
       work,required_figures=required_figures)["status"] not in (
       "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
       "NO_REQUIRED_SOURCE_FIGURES",
       "NO_PRINTED_SOURCE_FIGURES"):
  raise ValueError("Reserved work rendered figure chain is not verified")

 # Preflight every destination before creating anything. Existing different
 # bytes are possible prior/user output and are never overwritten.
 for name in assets:
  target=source.parent/name
  if target.exists() or target.is_symlink():
   if (target.is_symlink() or not target.is_file()
         or sha(target)!=sha(stage/name)):
    raise RuntimeError("Never overwrite mismatched reserved artifact: "+name)
  pending=target.with_name("."+target.name+".reserved_stage_pending")
  if pending.exists() or pending.is_symlink():
   raise RuntimeError("Unreconciled reserved stage publication: "+name)
 provenance={
   "method":"ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS",
   "source_sha256":expected_source,"subchapter":key,
   "slides_pdf_sha256":proof["slide_pdf_sha256"],
   "slides_tex_sha256":proof["slide_tex_sha256"],
   "original_equations":proof.get("original_equations",[]),
   "source_academic_content":"source_pdf_literal_statements_not_rewritten",
   "scientific_check":science,
   "not_a_gemini_generated_slide_deck":True,"new_slide_requests":0,
   "stage":"slideshow_ready_for_narration_final_QA"}
 provenance_path=source.parent/"source_excerpt_lecture_provenance_v1.json"
 if provenance_path.exists() or provenance_path.is_symlink():
  if provenance_path.is_symlink() or not provenance_path.is_file():
   raise RuntimeError("Unsafe existing source deck provenance")
  existing=json.loads(provenance_path.read_text(encoding="utf8"))
  for field,value in provenance.items():
   if existing.get(field)!=value:
    raise RuntimeError("Existing source deck provenance mismatch: "+field)
 reconcile_source_figure_handoff(
   work,source.parent,verify_rendered=False,
   required_figures=required_figures)
 for name in assets:
  target=source.parent/name
  if target.is_file():continue
  pending=target.with_name("."+target.name+".reserved_stage_pending")
  shutil.copy2(stage/name,pending)
  if sha(pending)!=sha(stage/name):
   raise RuntimeError("Reserved stage copy changed: "+name)
  os.replace(pending,target)
 final_figures=reconcile_source_figure_handoff(
   work,source.parent,verify_rendered=True,
   required_figures=required_figures)
 if final_figures["status"] not in (
       "EXACT_ORIGINAL_SOURCE_FIGURE_HANDOFF_VERIFIED",
       "NO_PRINTED_SOURCE_FIGURES"):
  raise ValueError("Reconciled section figure chain was not verified")

 if not provenance_path.exists():
  persistent_write(provenance_path,provenance)
 return {
   "status":"RESERVED_STAGE_PUBLICATION_RECONCILED_NO_PROVIDER_REPLAY",
   "subchapter":key,"source_sha256":expected_source,
   "slides_pdf_sha256":proof["slide_pdf_sha256"],
   "slides_tex_sha256":proof["slide_tex_sha256"],
   # Record the post-publication rendered-pixel proof. The preliminary
   # handoff above deliberately runs without a rendered check because the
   # section slides do not exist yet; returning it made a successful repair
   # look incomplete to receipt consumers and changed across restarts.
   "source_figure_handoff":final_figures,
   "provider_outcome":"UNKNOWN_PRESERVED",
   "provider_submission_replay_authorized":False,
   "narration_started_by_reconciliation":False,
   "completion_authorized":False,
   "delivery_status":"STAGED_ONLY_NOT_COMPLETED"}


def _source_only_stage_assets(stage:Path,proof:dict,
                              expected_source:str)->list[str]:
 """Return a verified local stage's publishable, provider-free assets."""
 stage=Path(stage)
 assets=["slides.tex","slides.pdf"]
 equations=proof.get("original_equations")
 if not isinstance(equations,list):
  raise ValueError("Invalid source-only stage equation inventory")
 for equation in equations:
  name=equation.get("filename")
  if (not isinstance(name,str) or Path(name).name!=name
       or not name.lower().endswith(".png")
       or equation.get("source_sha256")!=expected_source):
   raise ValueError("Unsafe source-only stage equation identity")
  assets.append(name)
 if len(assets)!=len(set(assets)):
  raise ValueError("Duplicate source-only stage publication asset")
 expected={
   "slides.tex":proof.get("slide_tex_sha256"),
   "slides.pdf":proof.get("slide_pdf_sha256"),
 }
 expected.update({row["filename"]:row.get("sha256") for row in equations})
 for name in assets:
  path=stage/name
  digest=expected.get(name)
  if (not path.is_file() or path.is_symlink()
       or not isinstance(digest,str) or len(digest)!=64
       or sha(path)!=digest):
   raise ValueError("Source-only stage asset SHA mismatch: "+name)
 return assets


def _rebuildable_reserved_stage(stage:Path,source:Path,key:str,
                                attempt:dict)->tuple[dict,list[str]]:
 """Authenticate an old local stage without accepting its old science gate.

 A later source-bound algorithm may correctly reject the old storyboard.  It
 is safe to rebuild that *local* zero-provider stage only when every old byte
 and the immutable source still match the reservation.  Provider outcome and
 narration authorization are deliberately outside this helper.
 """
 stage,source=Path(stage),Path(source)
 work=source.parent/".microgen_work"
 if (attempt.get("reserved") is not True
       or attempt.get("status") not in (
          "RECOVERY_RESERVED_NO_REPLAY","BLOCKED_PUBLISH_AFTER_RESERVATION")
       or attempt.get("subchapter")!=key):
  raise ValueError("No rebuildable reserved no-replay stage receipt")
 expected=attempt.get("source_sha256")
 if (not isinstance(expected,str) or len(expected)!=64
       or sha(source)!=expected):
  raise ValueError("Reserved rebuild source identity mismatch")
 proof_path=stage/"source_excerpt_deck_verification_v1.json"
 if not proof_path.is_file() or proof_path.is_symlink():
  raise ValueError("Reserved rebuild stage proof absent")
 proof=json.loads(proof_path.read_text(encoding="utf8"))
 equations=proof.get("original_equations")
 if (proof.get("status")!="ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED"
       or proof.get("delivery_status")!="STAGED_ONLY_NOT_COMPLETED"
       or proof.get("subchapter")!=key
       or proof.get("source_sha256")!=expected
       or proof.get("new_gemini_slide_requests")!=0
       or proof.get("slides")!=18
       or proof.get("original_source_figure_chain")!="PASS"
       or proof.get("rendered_original_source_figure_chain")!="PASS"
       or not isinstance(equations,list)
       or proof.get("source_equation_count")!=len(equations)
       or not candidate_current(stage,key,expected)):
  raise ValueError("Reserved rebuild candidate identity is stale")
 staged_source=stage/"source.pdf"
 if (not staged_source.is_file() or staged_source.is_symlink()
       or sha(staged_source)!=expected
       or not (work/"source.pdf").is_file()
       or (work/"source.pdf").is_symlink()
       or sha(work/"source.pdf")!=expected):
  raise ValueError("Reserved rebuild original PDF identity mismatch")
 required=_proof_required_figures(proof)
 if verify_figure_crops(stage)["status"] not in (
       "ALL_PRINTED_SOURCE_FIGURE_CROPS_VERIFIED","NO_PRINTED_FIGURES"):
  raise ValueError("Reserved rebuild source crops are unverified")
 if verify_rendered_pdf_source_figures(
       stage,required_figures=required)["status"] not in (
       "SOURCE_CAPTION_PNG_LATEX_RENDERED_PDF_CHAIN_VERIFIED",
       "NO_REQUIRED_SOURCE_FIGURES"):
  raise ValueError("Reserved rebuild rendered source figures are unverified")
 assets=_source_only_stage_assets(stage,proof,expected)
 # A saved or attempted narration is tied to the old deck.  Without an
 # independent provider log proving no Send, this path must never touch it.
 protected=("script.txt","gemini_narration_transport_attempts.json")
 if any((folder/name).exists() or (folder/name).is_symlink()
        for folder in (work,source.parent) for name in protected):
  raise ValueError("Reserved rebuild blocked by narration/provider evidence")
 completion=source.parent/".microgen_completion.json"
 if completion.exists() or completion.is_symlink():
  raise ValueError("Reserved rebuild cannot alter a completed lecture")
 return proof,assets


def _preflight_repaired_stage_targets(source:Path,stage:Path,
                                      proof:dict,assets:list[str],*,
                                      superseded_assets:list[str]=())->None:
 """Never mutate work when published/user output conflicts with repair."""
 source,stage=Path(source),Path(stage)
 section=source.parent
 for name in assets:
  target=section/name
  if target.exists() or target.is_symlink():
   if (target.is_symlink() or not target.is_file()
         or sha(target)!=sha(stage/name)):
     raise RuntimeError("Never overwrite mismatched repaired artifact: "+name)
 for name in sorted(set(superseded_assets)-set(assets)):
  target=section/name
  if target.exists() or target.is_symlink():
   # The local work cache is controller-owned, but a section-level artifact
   # can be user/prior output.  Never delete it during stage reconciliation.
   raise RuntimeError("Never remove published superseded artifact: "+name)
 provenance=section/"source_excerpt_lecture_provenance_v1.json"
 if provenance.exists() or provenance.is_symlink():
  if provenance.is_symlink() or not provenance.is_file():
   raise RuntimeError("Unsafe repaired source deck provenance")
  existing=json.loads(provenance.read_text(encoding="utf8"))
  expected={
    "method":"ORIGINAL_PDF_EXCERPT_DECK_ZERO_GEMINI_SLIDE_SENDS",
    "source_sha256":proof["source_sha256"],
    "subchapter":proof["subchapter"],
    "slides_pdf_sha256":proof["slide_pdf_sha256"],
    "slides_tex_sha256":proof["slide_tex_sha256"],
    "new_slide_requests":0,
  }
  for field,value in expected.items():
   if existing.get(field)!=value:
    raise RuntimeError("Existing repaired provenance mismatch: "+field)


def _replace_invalid_reserved_work_stage(
        old_stage:Path,new_stage:Path,source:Path,
        old_assets:list[str],new_assets:list[str])->None:
 """Crash-resumably replace only bytes authenticated to old/new stages."""
 old_stage,new_stage=Path(old_stage),Path(new_stage)
 work=Path(source).parent/".microgen_work"
 pending=[]
 for name in new_assets:
  working=work/name
  old_digest=(sha(old_stage/name) if name in old_assets else None)
  new_digest=sha(new_stage/name)
  if working.exists() or working.is_symlink():
   if not working.is_file() or working.is_symlink():
    raise ValueError("Reserved work asset absent or unsafe: "+name)
   digest=sha(working)
  else:
   digest=None
  if digest not in (old_digest,new_digest):
    raise ValueError("Reserved work contains unknown bytes: "+name)
  if digest==new_digest:
   continue
  temp=working.with_name("."+working.name+".reserved_source_rebuild_pending")
  if temp.exists() or temp.is_symlink():
   if temp.is_symlink() or not temp.is_file() or sha(temp)!=new_digest:
    raise RuntimeError("Unreconciled reserved source rebuild: "+name)
  else:
   shutil.copy2(new_stage/name,temp)
   if sha(temp)!=new_digest:
    raise RuntimeError("Reserved source rebuild copy changed: "+name)
  pending.append((name,temp,new_digest))
 # Every replacement has been prepared and verified before the first swap.
 # A crash between swaps leaves only an old/new mixture, which the next tick
 # recognizes and finishes; no third-party or unknown bytes are accepted.
 for name,temp,new_digest in pending:
  os.replace(temp,work/name)
  if sha(work/name)!=new_digest:
   raise RuntimeError("Reserved source rebuild handoff changed: "+name)
 for name in new_assets:
  if sha(work/name)!=sha(new_stage/name):
   raise RuntimeError("Reserved source rebuild is incomplete: "+name)
 # Remove only controller-work bytes authenticated to the superseded stage.
 # Their exact recovery copies remain in old_stage.  A crash between removals
 # is resumable because already absent old-only assets are accepted next tick.
 for name in sorted(set(old_assets)-set(new_assets)):
  working=work/name
  if not working.exists() and not working.is_symlink():
   continue
  if (not working.is_file() or working.is_symlink()
        or sha(working)!=sha(old_stage/name)):
   raise ValueError("Superseded work asset contains unknown bytes: "+name)
  working.unlink()
  if working.exists() or working.is_symlink():
   raise RuntimeError("Superseded source asset removal is incomplete: "+name)


def reconcile_reserved_stage_with_source_rebuild(
        reserved_stage:Path,source:Path,key:str,attempt:dict,
        current_code_sha:str,*,required_concepts:tuple[str,...]|list[str])->dict:
 """Reconcile a reserved claim, rebuilding only a rejected local PDF stage.

 The provider reservation is never reset and no narration/model worker is
 called.  A stage that still satisfies today's full source/science gate is
 published byte-for-byte through the ordinary reconciler.  Only a currently
 rejected but otherwise authenticated zero-Send stage may be superseded by a
 new immutable source-only stage bound to the current code SHA.
 """
 reserved_stage,source=Path(reserved_stage),Path(source)
 expected=attempt.get("source_sha256")
 creating_code=attempt.get("code_sha")
 if reserved_stage!=candidate_stage_path(key,expected,creating_code):
  raise ValueError("Reserved stage path does not match creating receipt")
 current_stage=candidate_stage_path(key,expected,current_code_sha)
 if current_stage==reserved_stage:
  return reconcile_reserved_stage_publication(
      reserved_stage,source,key,attempt)

 old_proof,old_assets=_rebuildable_reserved_stage(
     reserved_stage,source,key,attempt)
 try:
  validate_source_bound_stage(
      reserved_stage,source,key,old_proof)
  science_and_visual_gate(reserved_stage,key)
 except ValueError as old_gate_error:
  # Rebuilding is authorized only because the present source/science gate
  # rejected the old local bytes.  Do not catch publication, I/O, provider,
  # or destination conflicts and reinterpret them as permission to rebuild.
  old_gate_failure=type(old_gate_error).__name__+": "+str(old_gate_error)[:300]
 else:
  return reconcile_reserved_stage_publication(
      reserved_stage,source,key,attempt)

 current_proof_path=current_stage/"source_excerpt_deck_verification_v1.json"
 if current_proof_path.is_symlink():
  raise RuntimeError("Current repaired reserved stage proof is unsafe")
 if not candidate_current(current_stage,key,expected):
  if current_stage.exists() or current_stage.is_symlink():
   raise RuntimeError("Current repaired reserved stage exists but is invalid")
  proof=render_source_deck(
      source,source.parent/".microgen_work",current_stage,key,expected,
      required_concepts=required_concepts)
  persistent_write(
      current_proof_path,proof)
 else:
  proof=json.loads(current_proof_path.read_text(encoding="utf8"))
 if (proof.get("status")!="ORIGINAL_PDF_EXCERPT_DECK_STAGED_VERIFIED"
       or proof.get("delivery_status")!="STAGED_ONLY_NOT_COMPLETED"
       or proof.get("new_gemini_slide_requests")!=0
       or proof.get("source_sha256")!=expected
       or proof.get("subchapter")!=key):
  raise ValueError("Repaired reserved stage is not zero-Send and staged-only")
 validate_source_bound_stage(current_stage,source,key,proof)
 science=science_and_visual_gate(current_stage,key)
 if science.get("full_lecture_production")!="NOT_STARTED":
  raise ValueError("Repaired reserved stage passed an invalid completion gate")
 new_assets=_source_only_stage_assets(current_stage,proof,expected)
 _preflight_repaired_stage_targets(
     source,current_stage,proof,new_assets,superseded_assets=old_assets)
 _replace_invalid_reserved_work_stage(
     reserved_stage,current_stage,source,old_assets,new_assets)
 result=reconcile_reserved_stage_publication(
     current_stage,source,key,attempt)
 return {
   **result,
   "status":"RESERVED_SOURCE_STAGE_REBUILT_AND_RECONCILED_NO_PROVIDER_REPLAY",
   "local_source_stage_rebuilt":True,
   "superseded_stage":reserved_stage.name,
   "reconciled_stage":current_stage.name,
   "superseded_stage_gate_error":old_gate_failure,
 }


def _run_worker(key:str,job:dict,entry:dict,*,start_stage:str="narration"):
 if start_stage not in ("narration","script_qa"):
  raise ValueError("Unsupported HP source-bound stage resume")
 log=CAM/"logs"/("latest_"+key.replace(".","_")+"_autonomous_source_video_v1.log")
 commands=[str(PY),"-X","utf8","-u","-m","selenium_pipeline",
  "--source-root",str(ROOT),"--subchapter",key,
  "--from-stage",start_stage,"--through-stage","video",
  "--communication-mode","selenium",
  "--tts-model","gemini-3.8-flash-lite-tts",
  "--tts-qa-model","gemini-3.8-flash","--tts-qa-threshold","99"]
 entry["command"]=commands
 entry["from_stage"]=start_stage
 entry["status"]="WORKER_RESERVED_NO_REPEAT"
 persistent_write(STATUS,entry)
 env=os.environ.copy()
 env.update(PYTHONIOENCODING="utf-8",PYTHONUTF8="1",PYTHONNOUSERSITE="1",
    SAFE_CHROME="1",MICROGEN_COMMUNICATION_MODE="selenium",
    MICROGEN_SELENIUM_ATTEMPTS="1")
 try:
  with log.open("a",encoding="utf8") as output:
   output.write("\n== Autonomous source-PDF original lecture recovery "+utc()+" ==\n")
   output.flush()
   worker=subprocess.run(commands,cwd=REPO,env=env,
     stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,
     timeout=21600,check=False)
  status="EXITED_"+str(worker.returncode)
  entry["worker_exit_code"]=worker.returncode
 except Exception as ex:
  status="WORKER_INTERRUPTED_NO_REPLAY"
  entry["error"]=type(ex).__name__+": "+str(ex)[:240]
 entry["status"]=status
 entry["completed_utc"]=utc()
 entry["official_completion_receipt"]=(ROOT/key.split(".")[0]/key/".microgen_completion.json").is_file()
 persistent_write(STATUS,entry)
 note("PRODUCTION_ATTEMPT_TERMINATED",key,status)
 return status

def resume_complete_saved_narration_after_qa_rejection(
        previous:dict,jobs:dict)->bool:
 """Recover the completed, already-submitted narration response without
 any new Gemini narration Send. Continue at stock SCRIPT_QA, not NARRATION.
 Every attempt has a durable one-time reservation before moving files.
 """
 if previous.get("status")!="EXITED_1" or previous.get("worker_exit_code")!=1:
  return False
 key=previous.get("subchapter")
 if not key or key not in jobs:return False
 job=jobs[key]
 src=ROOT/key.split(".")[0]/key/"source.pdf"
 folder=src.parent
 work=folder/".microgen_work"
 prior_log=CAM/"logs"/("latest_"+key.replace(".","_")+"_autonomous_source_video_v1.log")
 resume=ARTIFACTS/("saved_gemini_narration_no_replay_"+key.replace(".","_")+".json")
 if resume.exists() or not (work/"script.rejected_selenium_attempt_1.txt").is_file():
  return False
 if not _allowed(key,job):
  return False
 if worker_alive():
  note("SAVED_NARRATION_RECOVERY_WAIT_SINGLE_WORKER",key)
  return False
 # Preserve the historical slide request claim rather than issuing a new
 # slides-generation request; this is a NARRATION saved-response recovery.
 old_claim=previous_claims(job["source_sha256"])
 if len(old_claim)!=1 or old_claim[0].get("model") not in ("neon","hydrogen"):
  return False
 if old_claim[0].get("status") not in ("SEND_MAY_HAVE_OCCURRED","RESPONSE_CAPTURED"):
  return False
 evidence=verify_rejected_saved_narration(
   source=src,work=work,section=folder,prior_log=prior_log,
   prior_status=previous["status"],
   prior_worker_exit=previous.get("worker_exit_code"),
   expected_source_sha256=job["source_sha256"])
 if not evidence:return False
 if worker_alive():
  note("SAVED_NARRATION_RECOVERY_RACE_AVOIDED",key)
  return False
 ARTIFACTS.mkdir(parents=True,exist_ok=True)
 entry={
   "subchapter":key,
   "status":"SAVED_GEMINI_NARRATION_RESERVED_NO_REPLAY",
   "reserved":True,
   "at_utc":utc(),
   "source_sha256":job["source_sha256"],
   "code_sha":cmdgit("rev-parse","HEAD",timeout=10),
   "prior_worker_failed_narration_after_saved_response":True,
   "prior_original_gemini_slide_claim_preserved":True,
   "original_slide_send_replays":0,
   "original_narration_send_replays":0,
   "start_from_script_qa_only":True,
   "saved_original_gemini_response":evidence,
 }
 # Both the current controller and all related HP work use the same shared
 # Windows file lock; the durable O_EXCL reservation additionally protects
 # a crash or Task Scheduler relaunch with uncertain provider outcomes.
 try:
  fd=os.open(str(resume),os.O_CREAT|os.O_EXCL|os.O_WRONLY)
 except FileExistsError:return False
 with os.fdopen(fd,"w",encoding="utf8") as stream:
  json.dump(entry,stream,indent=2)
  stream.flush()
  os.fsync(stream.fileno())
 try:
  original=Path(evidence["candidate"])
  pending=work/".script.txt.saved_gemini_no_replay_pending"
  if pending.exists() or (work/"script.txt").exists():
   raise RuntimeError("Existing narration emerged after reservation")
  shutil.copy2(original,pending)
  if sha(pending)!=evidence["script_sha256"]:
   raise RuntimeError("Saved Gemini narration changed during handoff")
  os.replace(pending,work/"script.txt")
  persistent_write(work/"source_bound_saved_gemini_narration_v1.json",{
    **evidence,
    "candidate_preserved":True,
    "new_Gemini_narration_sends":0,
    "entrypoint":"hp_long_horizon_source_recovery_v1",
    "requested_first_stage":"script_qa",
    "at_utc":utc(),
  })
  note("SAVED_COMPLETE_GEMINI_NARRATION_REUSED_WITH_ZERO_NEW_SENDS",
       key,evidence["script_sha256"])
  _run_worker(key,job,entry,start_stage="script_qa")
 except Exception as ex:
  entry["status"]="SAVED_NARRATION_RECOVERY_QUARANTINED_NO_REPEAT"
  entry["error"]=type(ex).__name__+": "+str(ex)[:300]
  persistent_write(STATUS,entry)
  note("SAVED_NARRATION_RESUME_BLOCKED",key,entry["error"])
 return True


def resume_verified_presend_source_figure_handoff(previous:dict,jobs:dict)->bool:
 """Resume only an old failed graphics preflight with proof no Gemini Send.

 Section receipt and prior global worker outcome jointly prove that the
 protected earlier request never got as far as sending narration. The new
 request is reserved DURABLY once and cannot be automatically repeated.
 """
 if previous.get("status") not in ("EXITED_1","EXITED_2"):return False
 key=previous.get("subchapter")
 if not key or key not in jobs:return False
 job=jobs[key]
 section=ROOT/key.split(".")[0]/key
 source=section/"source.pdf"
 work=section/".microgen_work"
 if not _allowed(key,job):return False
 receipt=ARTIFACTS/("attempt_"+key.replace(".","_")+".json")
 resume=ARTIFACTS/("presend_manifest_handoff_resume_"+key.replace(".","_")+".json")
 if resume.exists() or not receipt.is_file():return False
 preceding=json.loads(receipt.read_text(encoding="utf8"))
 if not preceding.get("reserved"):return False
 original_log=CAM/"logs"/("latest_"+key.replace(".","_")+"_autonomous_source_video_v1.log")
 if not confirmed_presend_manifest_failure(
        original_log,work=work,lecture=section,
        source_sha256=job["source_sha256"],
        preceding_claims=previous_claims(job["source_sha256"]),
        prior_worker_exit=previous.get("worker_exit_code"),
        prior_subchapter=key,prior_source_receipt=preceding):
  return False
 if worker_alive():
  note("PRE_SEND_FIGURE_RECOVERY_BUSY_AVOIDED",key);return False
 # Reconcile immutable original diagram chain, and verify all displayed
 # source figures in the published MP4 slide PDF. No provider is contacted.
 evidence=reconcile_source_figure_handoff(work,section,verify_rendered=True)
 if evidence["status"]!="EXACT_ORIGINAL_SOURCE_FIGURE_HANDOFF_VERIFIED":
  raise ValueError("Source graphic handoff not verified")
 if not valid("slides",section) or slide_pages(section)!=18:
  raise RuntimeError("Published source grounded slide deck failed reader")
 payload={
   "subchapter":key,"status":"ONE_TIME_PRESEND_FIGURE_MANIFEST_RESUME_RESERVED",
   "reserved":True,"old_worker_exit_code":previous["worker_exit_code"],
   "old_worker_outcome":"FAILED_BEFORE_ANY_GEMINI_NARRATION_SEND",
   "old_slide_send_claim_preserved":True,"new_slide_requests":0,
   "source_sha256":job["source_sha256"],
   "slides_pdf_sha256":sha(section/"slides.pdf"),
   "source_figure_handoff_evidence":evidence,
   "code_sha":cmdgit("rev-parse","HEAD",timeout=10),
   "reserved_at_utc":utc(),
 }
 # If a prior untracked request arrives after reservation, the original
 # one-time receipt prevents any further automatic replay.
 persistent_write(resume,payload)
 note("VERIFIED_OLD_PRE_SEND_MANIFEST_HANDOFF_REPAIRED",key,
      "Original figure-ledger/source photos restored; once-only narration")
 _run_worker(key,job,payload)
 return True


def tick(prepare_only:bool=False):
 CAM.mkdir(parents=True,exist_ok=True)
 REPORT.parent.mkdir(parents=True,exist_ok=True)
 fd=LOCK.open("a+b")
 try:
  msvcrt.locking(fd.fileno(),msvcrt.LK_NBLCK,1)
 except OSError:
  print("HP_LONG_HORIZON_REPAIR_PREVIOUS_TICK_ACTIVE");return
 try:
  if worker_alive():
   note("WAIT_SINGLE_GENERATION_WORKER")
   return
  if cmdgit("status","--porcelain",timeout=10):
   note("WAIT_CLEAN_MAIN_CHECKOUT");return
  head=cmdgit("rev-parse","HEAD",timeout=10)
  try:cmdgit("fetch","origin","main",timeout=65)
  except Exception as e:
   note("WAIT_GITHUB_FETCH",info=str(e));return
  if head!=cmdgit("rev-parse","origin/main",timeout=10):
   note("WAIT_PRODUCTION_CUTOVER",info=head[:10]);return
  # A complete lecture receipt always wins over queued/failed history.
  previous=json.loads(STATUS.read_text("utf8")) if STATUS.exists() else {}
  if previous.get("status")=="WORKER_RESERVED_NO_REPEAT":
   # A prior controller process may have died after reserving a request.
   # Keep its subchapter quarantined but ALWAYS continue with other jobs.
   # The per-section receipt and unchanged old Gemini claim prevent replay.
   note("UNFINISHED_CLAIM_QUARANTINED",previous.get("subchapter",""),
        "previous process may have submitted a request; scan remaining jobs")
  jobs=_jobs_by_key()
  if not prepare_only and resume_complete_saved_narration_after_qa_rejection(previous,jobs):
   # Use the exact previously captured Gemini script. TTS/MP4 are still
   # subject to all stock QA gates. NEVER submit another narration Send.
   return
  if not prepare_only and resume_verified_presend_source_figure_handoff(previous,jobs):
   # A proven pre-Send local failure has been repaired and exactly one
   # original-source lecture run has been launched. Skip all other work.
   return
  for key,job in jobs.items():
   src=ROOT/key.split(".")[0]/key/"source.pdf"
   if src.is_file() and completed_lecture(src):continue
   if not _allowed(key,job):continue
   if key not in POLICY:continue
   claim=previous_claims(job["source_sha256"])
   # Protect uncertain/outcome-unknown original model requests.
   # Eligible prior claim is exactly one historical neon slide Send;
   # additional claims (possibly narration or new providers) fail closed.
   if len(claim)!=1 or claim[0].get("model") not in ("neon","hydrogen"):
    continue
   if claim[0].get("status") not in ("SEND_MAY_HAVE_OCCURRED","RESPONSE_CAPTURED"):
    continue
   work=src.parent/".microgen_work"
   if (work/"script.txt").exists() or (work/"gemini_narration_transport_attempts.json").exists():
    # Recovery of a true pre-existing narration is a different registry path.
    continue
   receipt=ARTIFACTS/("attempt_"+key.replace(".","_")+".json")
   stage=candidate_stage_path(key,job["source_sha256"],head)
   if receipt.exists():
    attempt=json.loads(receipt.read_text("utf8"))
    if attempt.get("reserved") and not completed_lecture(src):
     # A potentially accepted narration Send must never be duplicated. An
     # interrupted exact local publication can still be finished without a
     # provider call, completion claim, or reservation reset.
     reserved_code=attempt.get("code_sha")
     try:
      reserved_stage=candidate_stage_path(
        key,job["source_sha256"],reserved_code)
     except (TypeError,ValueError):
      note("RESERVED_STAGE_IDENTITY_INVALID",key,
           "reservation lacks a valid creating code SHA")
      continue
     if ((work/"slides.tex").is_file() and (work/"slides.pdf").is_file()
           and candidate_current(reserved_stage,key,job["source_sha256"])):
      try:
       reconciled=reconcile_reserved_stage_with_source_rebuild(
         reserved_stage,src,key,attempt,head,
         required_concepts=POLICY[key])
       persistent_write(ARTIFACTS/(
         "provider_claim_stage_reconciliation_"+key.replace(".","_")+".json"),
         {**reconciled,"reconciled_at_utc":utc(),"code_sha":head})
       note("RESERVED_STAGE_PUBLISHED_WITHOUT_PROVIDER_REPLAY",key,
            reconciled["slides_pdf_sha256"])
      except Exception as ex:
       note("RESERVED_STAGE_RECONCILIATION_BLOCKED",key,
            type(ex).__name__+": "+str(ex)[:300])
     continue
    if (str(attempt.get("status","")).startswith("BLOCKED_")
           and attempt.get("code_sha")==head):
     # 30-minute blocker rule: don't waste scheduled ticks repeating a
     # known-failed local approach. Skip now, revisit on a newer code SHA.
     continue
   # Bind candidate to the EXACT verified source, current code commit and
   # original extraction algorithm. An older staged deck must never be
   # silently reused after its science/section-boundary logic was repaired.
   if not candidate_current(stage,key,job["source_sha256"]):
    if stage.exists():
     note("CANDIDATE_STAGING_PREVIOUSLY_FAILED",key,str(stage))
     continue
    try:
     proof=render_source_deck(
       src,work,stage,key,job["source_sha256"],
       required_concepts=POLICY[key])
     persistent_write(stage/"source_excerpt_deck_verification_v1.json",proof)
     note("NEW_SOURCE_EXCERPT_DECK_VERIFIED",key,proof["slide_pdf_sha256"])
    except Exception as ex:
     persistent_write(receipt,{
       "subchapter":key,"status":"BLOCKED_SOURCE_CANDIDATE_QA",
       "code_sha":head,"source_sha256":job["source_sha256"],
       "reason":type(ex).__name__+": "+str(ex)[:320],
       "blocked_at_utc":utc()})
     note("SOURCE_DECK_CANDIDATE_BLOCKED",key,type(ex).__name__+": "+str(ex)[:230])
     continue
   try:
    gate=science_and_visual_gate(stage,key)
   except Exception as ex:
    persistent_write(receipt,{
      "subchapter":key,"status":"BLOCKED_PEDAGOGIC_QA",
      "code_sha":head,"source_sha256":job["source_sha256"],
      "reason":type(ex).__name__+": "+str(ex)[:400],
      "blocked_at_utc":utc()})
    note("SOURCE_DECK_PEDAGOGIC_QA_BLOCKED",key,type(ex).__name__+": "+str(ex)[:220])
    continue
   if prepare_only:
    note("PREPARED_ONLY_QA_PASS_NO_PRODUCTION",key,gate)
    return
   if (work/"slides.tex").exists() or (work/"slides.pdf").exists():
    # Never rewrite a possibly good response already saved.
    note("WORK_ALREADY_HAS_SLIDES",key)
    continue
   if worker_alive():
    note("WORKER_RACE_AVOIDED",key);return
   # Reserve the original section before any new provider Send.
   marker={"subchapter":key,"status":"RECOVERY_RESERVED_NO_REPLAY",
     "reserved":True,"code_sha":head,"source_sha256":job["source_sha256"],
     "prior_ambiguous_Gemini_slide_claim_preserved":True,
     "original_prior_slide_send_replays":0,"scientific_gate":gate,
     "started_utc":utc()}
   if receipt.exists():
    existing=json.loads(receipt.read_text("utf8"))
    if existing.get("reserved"):
     continue
   persistent_write(receipt,marker)
   try:
    provenance=promote_candidate(stage,src,key,gate)
   except Exception as ex:
    marker["status"]="BLOCKED_PUBLISH_AFTER_RESERVATION"
    marker["error"]=type(ex).__name__+": "+str(ex)[:300]
    persistent_write(receipt,marker)
    note("PUBLISH_SOURCE_DECK_BLOCKED",key,marker["error"])
    continue
   note("PROMOTED_NEW_SOURCE_DECK",key,provenance["slides_pdf_sha256"])
   _run_worker(key,job,marker)
   # Exactly one expensive generation attempt in this invocation.
   return
  note("ALL_CURRENT_SOURCE_EXCERPT_REPAIRS_PROCESSED_OR_WAITING",
       info="Figure crop failures require separate verified code repairs")
 finally:
  try:msvcrt.locking(fd.fileno(),msvcrt.LK_UNLCK,1)
  finally:fd.close()

def main(argv=None):
 parser=argparse.ArgumentParser()
 parser.add_argument("--prepare-only",action="store_true")
 args=parser.parse_args(argv)
 tick(prepare_only=args.prepare_only)
 return 0

if __name__=="__main__":raise SystemExit(main())
