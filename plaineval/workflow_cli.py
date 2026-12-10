"""Standalone prepare, review-validation and report commands."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import create_demo
from .report.review import validate_review
from .report.render import write_report
from .report.summary import write_summary
from .rubric.protocol import PROTOCOL
from .rubric.layered import INDICATORS, METHODS, contract as layered_contract, upgrade_catalog
from .rubric.instance import contract as instance_contract, synchronize, summary as instance_summary
from .workflow import prepare_case, read_json, sha256, write_json
from .rubric.indicators import rubric

COMMANDS = {"prepare", "instances", "check", "report", "summary", "demo", "rubric"}


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="plaineval", description="五层可理解性评估：候选准备、保存裁决、校验计分和原文定位报告。")
    commands = parser.add_subparsers(dest="command")
    prepare = commands.add_parser("prepare", help="生成候选和未判定模板，不自动判错")
    prepare.add_argument("case_dir")
    prepare.add_argument("--force", action="store_true", help="明确覆盖已有prepared.json和review.json")
    prepare.add_argument("--stanza-model-dir", help="可选：已下载的本地Stanza模型目录，不自动下载")
    instances = commands.add_parser("instances", help="确认句段后生成或同步逐实例未核验队列，保留未变裁决")
    instances.add_argument("case_dir")
    instances.add_argument("--upgrade-catalog", action="store_true",
                           help="归档旧review并升级指标；新增指标保持未核验，原始输入不改写")
    check = commands.add_parser("check", help="校验保存裁决和计分；不重新运行候选器")
    check.add_argument("case_dir")
    check.add_argument("--allow-incomplete", action="store_true")
    check.add_argument("-o", "--out", help="将验证和计分结果写入JSON")
    report = commands.add_parser("report", help="从已保存裁决生成单文件HTML")
    report.add_argument("case_dir")
    report.add_argument("--html", required=True)
    summary = commands.add_parser("summary", help="汇总多个案例，生成首页与逐案例报告")
    summary.add_argument("case_dirs", nargs="+")
    summary.add_argument("--out", required=True, help="生成index.html、summary.json及案例页的目录")
    demo = commands.add_parser("demo", help="创建并运行明确标注的合成示例")
    demo.add_argument("--out", default="out/demo")
    commands.add_parser("rubric", help="输出五层判据（28对象59项指标）")
    parser.epilog = "旧版兼容：plaineval legacy <旧参数>；旧CLI的历史写法仍可使用。"
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepared, _ = prepare_case(args.case_dir, force=args.force, stanza_model_dir=args.stanza_model_dir)
            print(json.dumps({"case_id": prepared["case_id"], "versions": list(prepared["versions"]),
                              "status": "pending", "message": "请依据rubric填写review.json；候选不等于错误。"},
                             ensure_ascii=False))
        elif args.command == "instances":
            root = Path(args.case_dir)
            prepared, review = read_json(root / "prepared.json"), read_json(root / "review.json")
            if review["prepared_sha256"] != sha256((root / "prepared.json").read_bytes()):
                raise ValueError("Preparation hash changed")
            if args.upgrade_catalog:
                archive = root / ("review-before-catalog-" + sha256((root / "review.json").read_bytes())[:12] + ".json")
                if not archive.exists():
                    write_json(archive, review)
                review["layered_review_contract"] = layered_contract()
                review["instance_review_contract"] = instance_contract()
            summaries = {}
            for side, version in prepared["versions"].items():
                judged = review["versions"][side]
                if args.upgrade_catalog:
                    judged["layered_review"] = upgrade_catalog(judged["layered_review"])
                judged["instance_review"] = synchronize(
                    version, judged["layered_review"], judged.get("instance_review"),
                    upgrade=args.upgrade_catalog)
                if judged["status"] == "full" and any(
                        instance_summary(judged["instance_review"])[key] for key in
                        ("unassessed_indicators", "unassessed_discovery")):
                    judged["status"] = "partial"
                summaries[side] = instance_summary(judged["instance_review"])
            write_json(root / "review.json", review)
            print(json.dumps(summaries, ensure_ascii=False))
        elif args.command == "check":
            result = validate_review(args.case_dir, require_complete=not args.allow_incomplete)
            if args.out:
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                write_json(args.out, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "report":
            result = write_report(args.case_dir, args.html)
            print(json.dumps({"html": str(Path(args.html)), "valid_samples": result["valid_samples"]},
                             ensure_ascii=False))
        elif args.command == "demo":
            folder = create_demo(args.out)
            result = write_report(folder, folder / "report.html")
            print(json.dumps({"case_dir": str(folder), "html": str(folder / "report.html"),
                              "scores": {key: item["score"] for key, item in result["versions"].items()}},
                             ensure_ascii=False))
        elif args.command == "summary":
            result = write_summary(args.case_dirs, args.out)
            print(json.dumps({"index": str(Path(args.out) / "index.html"),
                              "cases": result["cases"]}, ensure_ascii=False))
        elif args.command == "rubric":
            print(json.dumps({"protocol": PROTOCOL,
                              "layered_review": {**layered_contract(), "methods": METHODS,
                                                 "indicators": {
                                                     key: {**value, "rubric": rubric(key)}
                                                     for key, value in INDICATORS.items()}},
                              "instance_review": instance_contract()},
                             ensure_ascii=False, indent=2))
        else:
            parser.print_help()
            return 2
    except ImportError as error:
        print(f"plaineval: {error}; optional parsing requires: python -m pip install '.[syntax]'",
              file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(f"plaineval: {error}", file=sys.stderr)
        return 1
    return 0
