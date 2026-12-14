"""Build and narrate analysis from stored evaluation evidence."""
import json
import re

from .comparison import compare
from .deepseek import chat
from .metrics import METRICS, TASK_FAMILIES
from .review import Review
from .run_inputs import RunInputError
from .training import training_facts

PROMPT_VERSION = "report-2"


def build_facts(settings, history, payload):
    refs = payload.get("runs")
    ours = payload.get("ours")
    if not isinstance(refs, list) or not 1 <= len(refs) <= 8:
        raise RunInputError("请选择 1 至 8 条运行")
    if any(not isinstance(ref, dict) or set(ref) != {"id", "source"}
           or not all(isinstance(value, str) for value in ref.values()) for ref in refs):
        raise RunInputError("运行引用无效")
    if len({(ref["source"], ref["id"]) for ref in refs}) != len(refs):
        raise RunInputError("运行不能重复")
    if ours is not None and (len(refs) < 2 or ours not in refs):
        raise RunInputError("请选择本次比较中的 Ours")
    reviews = [Review(settings, history, ref["source"], ref["id"]) for ref in refs]
    evidence, pairs = {}, set()

    def add(kind, **value):
        evidence[f"e{len(evidence) + 1}"] = {"kind": kind, **value}

    for ref, review in zip(refs, reviews):
        summary = review.summary()
        add("protocol", run=ref, model=summary["model_name"], dataset=summary["dataset_id"],
            scope=summary["scope"], training=training_facts(review.snapshot),
            task_protocol=summary.get("task_protocol"))
        for row in summary["rows"]:
            metric, condition = row["metric"], row["condition"]
            pairs.add((metric, condition))
            add("metric", run=ref, row=row, higher_better=METRICS[metric].higher_better)
            if len(refs) == 1 and not condition and row["family"] not in TASK_FAMILIES:
                distribution = review.distribution(metric)
                add("distribution", run=ref, **{key: distribution[key] for key in (
                    "metric", "q1", "median", "q3", "status_counts", "best_samples", "worst_samples")})
        for family, task in summary["tasks"].items():
            add("task", run=ref, family=family, class_rows=task.get("class_rows", []),
                confusion=task.get("confusion_matrix"))
    if len(refs) > 1:
        for metric, condition in sorted(pairs, key=lambda pair: (bool(pair[1]), pair[0], pair[1] or "")):
            rows = compare(reviews, metric, condition)["runs"]
            fraction_metric = METRICS[metric].family in TASK_FAMILIES
            reference = next((row for row in rows if ours == {
                "id": row["id"], "source": row["source"]}), None)
            entries = []
            for row in rows:
                entry = {key: row[key] for key in ("id", "source", "rank", "group", "reason", "comparisons")}
                left, right = (reference or {}).get("row"), row["row"]
                score = right["mean"] if right else None
                entry.update(score=score, ours_score=left["mean"] if left else None,
                             delta=None, delta_percentage_points=None, outcome=None)
                if reference and row is not reference and left and left["mean"] is not None and score is not None:
                    delta = left["mean"] - score
                    direction = 1 if METRICS[metric].higher_better else -1
                    entry.update(delta=delta, outcome=("tie" if not delta else
                                 "higher_score_quality" if direction * delta > 0 else "lower_score_quality"),
                                 delta_percentage_points=delta * 100 if fraction_metric else None,
                                 comparable=bool(reference["group"] and reference["group"] == row["group"]))
                entries.append(entry)
            add("comparison", metric=metric, condition=condition, entries=entries,
                unit="fraction" if fraction_metric else "metric_scale",
                higher_better=METRICS[metric].higher_better)
    return {"schema_version": 1, "runs": refs, "ours": ours, "evidence": evidence}


def analyze(facts):
    evidence = facts["evidence"]
    # The downloaded facts retain all rows. The briefing prioritizes aggregate rows.
    prioritized = sorted(evidence, key=lambda key: bool(
        evidence[key].get("condition") or evidence[key].get("row", {}).get("condition")))
    briefing = {}
    size = 0
    for key in prioritized:
        item = evidence[key]
        size += len(json.dumps(item, ensure_ascii=False))
        if size > 85000:
            break
        briefing[key] = item
    prompt = (
        "你是红外与可见光融合评测助手。只根据给定事实进行中文分析。"
        "每条结论附证据 ID。表格展示原数值，文字结论只解释方向、取舍与限制，"
        "禁止写具体数字，禁止把描述性差值写成正式排名、统计显著或视觉因果。"
        "训练来源只作解释信息，不得因为未知、不同数据集或同源而拒绝指标协议兼容的数值比较。"
        "区分同一训练/测试划分（提示可能重叠）、同数据集不同划分、跨数据集泛化、相关数据集泛化、无需训练和来源未知。"
        "默认下游检测/分割权重以融合图像为输入，是融合到下游任务的基准权重；训练时具体采用哪种融合算法不在本系统的来源声明中推断。"
        "对 Ours 与基线给出描述性差值，并说明训练来源类别，不将差值解释成因果。"
        '返回 json，格式 {"findings":[{"claim":"结论","evidence_ids":["e1"]}],'
        '"tradeoffs":[{"claim":"取舍","evidence_ids":["e2"]}],'
        '"limitations":[{"claim":"限制","evidence_ids":["e1"]}]}。'
    )
    mode = "单运行" if len(facts["runs"]) == 1 else "多运行，优先解释 Ours 与各基线的差别"
    for _ in range(2):
        message, model = chat([{"role": "system", "content": prompt},
                               {"role": "user", "content": json.dumps(
                                   {"mode": mode, "ours": facts["ours"], "evidence": briefing},
                                   ensure_ascii=False, allow_nan=False)}])
        try:
            report = json.loads(message.get("content") or "")
            if set(report) != {"findings", "tradeoffs", "limitations"} or not report["findings"]:
                raise ValueError
            for rows in report.values():
                if not isinstance(rows, list) or len(rows) > 15:
                    raise ValueError
                for row in rows:
                    claim, ids = row["claim"], row["evidence_ids"]
                    if (not isinstance(claim, str) or not 1 <= len(claim) <= 700
                            or re.search(r"(?<![A-Za-z-])\d+(?:\.\d+)?", claim)
                            or not isinstance(ids, list) or not ids or any(key not in briefing for key in ids)):
                        raise ValueError
            return {"facts": facts, "report": report, "provider_model": model, "prompt_version": PROMPT_VERSION}
        except (KeyError, TypeError, ValueError):
            prompt += " 上一次未通过字段或引用校验。请严格返回格式规定的对象。"
    raise RunInputError("AI 分析未通过结构或证据校验")
