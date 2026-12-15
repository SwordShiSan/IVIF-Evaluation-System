"""Regression checks for AI job boundaries and evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from evaluation.ai_analysis import analyze
from evaluation.ai_import import (
    _copy_candidate_source, _copy_validation_catalog, _repair_correction, _search_source, _smoke_acceptance,
    _source_random_candidates, _validate_adapter_entrypoints,
    _validate_source_edit_consistency,
    ask_agent, extract, import_model,
)
from evaluation.deepseek import chat as deepseek_chat
from evaluation.run_inputs import RunInputError, Settings
from evaluation.run_inputs import directory_digest, file_digest
from evaluation.training import comparison_training_signature, training_declaration, training_facts, with_configured_training
from evaluation.worker import _model_outputs


class AiPhaseTests(TestCase):
    def test_ai_validation_sandbox_copies_only_selected_published_dataset_releases(self):
        from evaluation.asset_catalog import dataset_is_published
        from evaluation.datasets import _digest
        from evaluation.run_store import RunStore, dataset_catalog

        with TemporaryDirectory() as folder:
            root = Path(folder)
            catalog_root = root / "catalog"
            catalog_root.mkdir()
            dataset_id = "dynamic-test-set"
            version = "a" * 64
            manifest = {"schema_version": 1, "dataset_id": dataset_id,
                        "dataset_version": version}
            manifest["manifest_sha256"] = _digest(manifest)
            (catalog_root / f"{dataset_id}.json").write_text(
                json.dumps(manifest), encoding="utf-8")

            source = RunStore(root / "source" / "runs.sqlite3")
            sandbox = RunStore(root / "sandbox" / "runs.sqlite3")
            timestamp = "2026-12-12T00:00:00+00:00"
            with source.engine.begin() as connection:
                for identifier in (dataset_id, "unselected-set"):
                    row_version = version if identifier == dataset_id else "b" * 64
                    connection.execute(dataset_catalog.insert().values(
                        release_id=f"{identifier}:{row_version}", dataset_id=identifier,
                        version=row_version, status="PUBLISHED", manifest_sha256=manifest["manifest_sha256"],
                        manifest_path=f"versions/{identifier}/{row_version}.json", source={},
                        cleaning_report={}, created_at=timestamp, published_at=timestamp,
                        updated_at=timestamp,
                    ))

            _copy_validation_catalog(source, sandbox, [dataset_id])
            settings = Settings(data_root=root / "data", catalog_root=catalog_root,
                                model_root=root / "models", state_root=root / "sandbox",
                                iqa_cache=root / "iqa")
            self.assertTrue(dataset_is_published(settings, sandbox, dataset_id))
            with sandbox.engine.connect() as connection:
                copied = connection.execute(dataset_catalog.select()).mappings().all()
            self.assertEqual([row["dataset_id"] for row in copied], [dataset_id])

    def test_retry_uses_last_runtime_failure_after_transient_deepseek_error(self):
        attempts = [
            {"stage": "真实样本验证：m3fd", "status": "FAILED", "error": "CLIP local path traceback"},
            {"stage": "DeepSeek 生成", "status": "FAILED", "error": "HTTP 503"},
        ]
        self.assertEqual(_repair_correction(attempts), "CLIP local path traceback")

    def test_smoke_validation_rejects_partial_metrics_and_missing_samples(self):
        accepted, _ = _smoke_acceptance("PARTIAL", {"planned_samples": 2}, 2, 1)
        self.assertFalse(accepted)
        accepted, _ = _smoke_acceptance("SUCCEEDED", {
            "planned_samples": 1, "metric_status_counts": {"ok": 1}}, 2, 1)
        self.assertFalse(accepted)
        accepted, reason = _smoke_acceptance("SUCCEEDED", {
            "planned_samples": 1, "metric_status_counts": {"ok": 1, "error": 1}}, 1, 2)
        self.assertFalse(accepted)
        self.assertIn("失败指标", reason)

    @patch("evaluation.deepseek.build_opener")
    def test_deepseek_ignores_stale_implicit_loopback_proxy_by_default(self, build_opener):
        from unittest.mock import patch as patch_env
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop",
            "message": {"content": "{}"}}], "model": "test-model"}).encode()
        opener = MagicMock()
        opener.open.return_value = response
        build_opener.return_value = opener
        with TemporaryDirectory() as folder:
            key_file = Path(folder) / "proxy-token"
            key_file.write_text("temporary-loopback-token", encoding="utf-8")
            with patch_env.dict("os.environ", {"IVIF_DEEPSEEK_KEY_FILE": str(key_file),
                "IVIF_DEEPSEEK_API_URL": "http://127.0.0.1:19123/chat/completions"}, clear=True):
                message, model = deepseek_chat([{"role": "user", "content": "{}"}])
        self.assertEqual(model, "test-model")
        self.assertEqual(message["content"], "{}")
        self.assertEqual(opener.open.call_args.args[0].full_url, "http://127.0.0.1:19123/chat/completions")
        self.assertEqual(build_opener.call_args.args[0].proxies, {})

    @patch("evaluation.deepseek.build_opener")
    def test_deepseek_insufficient_balance_is_actionable(self, build_opener):
        from urllib.error import HTTPError
        from unittest.mock import patch as patch_env
        from evaluation.run_inputs import RunInputError

        build_opener.return_value.open.side_effect = HTTPError("https://example.com", 402, "", {}, None)
        with TemporaryDirectory() as folder:
            key_file = Path(folder) / "key"
            key_file.write_text("test-key", encoding="utf-8")
            with patch_env.dict("os.environ", {"IVIF_DEEPSEEK_KEY_FILE": str(key_file)}, clear=True):
                with self.assertRaisesRegex(RunInputError, "余额不足"):
                    deepseek_chat([{"role": "user", "content": "{}"}])

    @patch("evaluation.deepseek.build_opener")
    def test_deepseek_proxy_requires_explicit_configuration(self, build_opener):
        from unittest.mock import patch as patch_env
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop",
            "message": {"content": "{}"}}], "model": "test-model"}).encode()
        opener = MagicMock()
        opener.open.return_value = response
        build_opener.return_value = opener
        with TemporaryDirectory() as folder:
            key_file = Path(folder) / "proxy-token"
            key_file.write_text("temporary-loopback-token", encoding="utf-8")
            with patch_env.dict("os.environ", {"IVIF_DEEPSEEK_KEY_FILE": str(key_file),
                "IVIF_DEEPSEEK_PROXY": "http://proxy.example:8080"}, clear=True):
                deepseek_chat([{"role": "user", "content": "{}"}])
        self.assertEqual(build_opener.call_args.args[0].proxies, {
            "http": "http://proxy.example:8080", "https": "http://proxy.example:8080"})

    @patch("evaluation.ai_jobs.import_model")
    def test_import_job_persists_live_attempt_progress_for_the_ui(self, import_model):
        from evaluation.ai_jobs import jobs, run_ai_job
        from evaluation.run_store import RunStore, now

        with TemporaryDirectory() as folder:
            store = RunStore(Path(folder) / "jobs.sqlite3")
            identifier = "a" * 32
            store.put(jobs, identifier, kind="import", status="QUEUED", payload={}, created_at=now())

            def run(_settings, current_store, job_id, _payload, progress):
                progress({"stage": "repairing", "attempt": 2, "attempt_limit": 5,
                          "message": "第 1 轮未通过，正在修复", "attempts": [
                              {"attempt": 1, "status": "FAILED", "error": "bad adapter"},
                              {"attempt": 2, "status": "RUNNING"}]})
                live = current_store.get(jobs, job_id)
                self.assertEqual(live["status"], "RUNNING")
                self.assertEqual(live["result"]["stage"], "repairing")
                return "SUCCEEDED", {"model_id": "model-v1"}

            import_model.side_effect = run
            self.assertTrue(run_ai_job(object(), store))
            result = store.get(jobs, identifier)
            self.assertEqual(result["status"], "SUCCEEDED")
            self.assertEqual(result["result"]["model_id"], "model-v1")

    @patch("evaluation.ai_import.isolated_runner_required")
    @patch("evaluation.metrics.probe_metrics", return_value=[])
    @patch("evaluation.ai_import.ask_agent")
    @patch("evaluation.api.register_package")
    @patch("evaluation.api.preview_run")
    @patch("evaluation.worker.evaluate")
    def test_import_retries_failed_sample_validation_and_registers_only_after_pass(
            self, evaluate, preview, register, ask, _probe, _isolation):
        from unittest.mock import MagicMock

        with TemporaryDirectory() as folder:
            root = Path(folder)
            state, model_root = root / "state", root / "models"
            inbox = state / "ai-imports" / "job-123"
            inbox.mkdir(parents=True)
            model_root.mkdir()
            with ZipFile(inbox / "upload.zip", "w") as archive:
                archive.writestr("checkpoint.pth", b"weights")
                archive.writestr("model.py", "def predict(): return 1\n")
            settings = Settings(data_root=root / "data", catalog_root=root / "catalog", model_root=model_root,
                                state_root=state, iqa_cache=root / "iqa", cpu_image="cpu-image",
                                cuda_image="cuda-image")
            store = MagicMock()
            store.engine.connect.return_value.__enter__.return_value.execute.return_value = []
            payload = {"name": "repair fixture", "folder": None, "weight": None,
                       "training": {"status": "declared", "datasets": [{"dataset_id": "fmb"}]},
                       "smoke": [{"dataset_id": "fmb", "scope": "val", "sample_ids": ["00043"],
                                  "metrics": ["en"], "device": "cpu", "task_mode": "auto"}]}
            first_plan = {"weight": "checkpoint.pth", "evidence": ["model.py:1"],
                          "adapter": "def describe(): return {}\ndef infer(request): return {}\n"}
            second_plan = {"weight": "checkpoint.pth", "evidence": ["model.py:1"],
                           "adapter": "def describe(): return {'inputs':['visible','infrared'],'artifacts':['fused_image']}\n"
                                      "def infer(request): return {'samples': []}\n"}
            ask.side_effect = [(first_plan, "deepseek"), *[(second_plan, "deepseek") for _ in range(4)]]

            def package(_settings, request):
                package_directory = settings.model_root / request["package"]
                return {"name": request["name"], "package": request["package"],
                        "entry": request["entry"], "weight": request["weight"],
                        "weight_sha256": file_digest(settings.model_root / request["weight"]),
                        "code_sha256": directory_digest(package_directory),
                        "training": payload["training"], "capabilities": {
                            "inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}}

            register.side_effect = package
            sample_snapshot = {"metrics": [{"id": "en"}], "samples": [{"sample_key": "00043"}],
                               "context": None, "downstream": None}
            preview.return_value = (sample_snapshot, None)
            calls = 0

            def run(temporary, request):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return "PARTIAL", {"planned_samples": 1, "metric_status_counts": {"error": 1}}
                run_root = temporary.state_root / "runs" / request["id"]
                run_root.mkdir(parents=True)
                (run_root / "fused.png").write_bytes(b"png")
                (run_root / "artifacts.json").write_text(json.dumps({"00043": {
                    "artifacts": {"fused_image": {"path": "fused.png", "sha256": "c" * 64}}}}),
                    encoding="utf-8")
                return "SUCCEEDED", {"planned_samples": 1, "metric_status_counts": {"ok": 1},
                                      "output_directory": f"runs/{request['id']}"}

            evaluate.side_effect = run
            progress = []
            result_status, result = import_model(settings, store, "job-123", payload,
                                                 progress=progress.append)
            self.assertEqual(result_status, "SUCCEEDED")
            self.assertEqual(ask.call_count, 2)
            self.assertIn("试跑状态为 PARTIAL", ask.call_args_list[1].args[2])
            self.assertEqual(len(result["attempts"]), 2, json.dumps(progress, ensure_ascii=False))
            self.assertEqual([item["status"] for item in result["attempts"]], ["FAILED", "SUCCEEDED"])
            self.assertEqual(store.put.call_count, 1)
            self.assertTrue((model_root / result["package"] / "validation.json").is_file())
            stored_package = store.put.call_args.kwargs["package"]
            self.assertEqual(directory_digest(model_root / result["package"]),
                             stored_package["code_sha256"])
            self.assertTrue((model_root / "ai-generated").is_dir())

    @patch("evaluation.worker.infer_model", return_value={"samples": []})
    @patch("evaluation.worker.stage_sample")
    @patch("evaluation.worker.verify_package")
    def test_worker_keeps_isolated_runner_marker_after_staging(self, verify, stage_sample, infer):
        from types import SimpleNamespace
        with TemporaryDirectory() as folder:
            root = Path(folder)
            directory = root / "ai-generated" / ("a" * 64)
            directory.mkdir(parents=True)
            (directory / "adapter.py").write_text("pass", encoding="utf-8")
            verify.return_value = directory, None
            snapshot = {"model_id": "model", "image": "test", "device": "cpu", "seed": 12345,
                        "metrics": [{"family": "fusion"}], "plan": [
                            {"provider": "model", "artifacts": ["fused_image"]}],
                        "samples": [{"sample_key": "sample", "eligible_metrics": ["fusion"]}],
                        "model": {"entry": "adapter.py", "weight_sha256": None,
                                  "capabilities": {"inputs": ["visible", "infrared"]},
                                  "code_sha256": directory_digest(directory)}}
            staging = root / "staging"
            staging.mkdir()
            _model_outputs(SimpleNamespace(data_root=root), snapshot, staging / "out", staging)
            self.assertEqual(infer.call_args.args[0].parent.name, "ai-generated")

    def test_worker_runs_optional_preprocessor_before_fusion_and_preserves_both_artifacts(self):
        from types import SimpleNamespace
        from PIL import Image

        with TemporaryDirectory() as folder:
            root = Path(folder)
            data_root = root / "data"
            source_root = data_root / "FMB" / "test"
            source_root.mkdir(parents=True)
            visible_path, infrared_path = source_root / "vis.png", source_root / "inf.png"
            Image.new("RGB", (8, 6), (20, 30, 40)).save(visible_path)
            Image.new("L", (8, 6), 60).save(infrared_path)
            sample = {
                "sample_key": "001", "sample_id": "001", "condition": "llsn",
                "eligible_metrics": ["fusion", "iqa"],
                "visible": {"path": "FMB/test/vis.png", "sha256": file_digest(visible_path),
                            "width": 8, "height": 6},
                "infrared": {"path": "FMB/test/inf.png", "sha256": file_digest(infrared_path),
                             "width": 8, "height": 6},
            }
            model_dir = root / "models" / "fusion"
            preprocessor_dir = root / "models" / "dfpir"
            model_dir.mkdir(parents=True)
            preprocessor_dir.mkdir(parents=True)
            (model_dir / "adapter.py").write_text("# fusion", encoding="utf-8")
            (preprocessor_dir / "adapter.py").write_text("# preprocessor", encoding="utf-8")
            model = {"entry": "adapter.py", "weight_sha256": None,
                     "code_sha256": directory_digest(model_dir),
                     "capabilities": {"inputs": ["visible", "infrared"]}}
            preprocessor = {"entry": "adapter.py", "weight_sha256": "a" * 64,
                            "code_sha256": directory_digest(preprocessor_dir)}
            snapshot = {
                "model_id": "fusion", "model": model, "image": "fusion-runtime",
                "device": "cpu", "seed": 12345,
                "metrics": [{"family": "fusion"}],
                "plan": [{"provider": "fusion", "artifacts": ["fused_image"]}],
                "samples": [sample], "context": None,
                "preprocessor": {"model_id": "dfpir", "model": preprocessor,
                                 "image": "preprocessor-runtime", "dataset_id": "ddl-12",
                                 "condition": "llsn", "input": "visible",
                                 "artifact": "enhanced_visible"},
            }
            staging, attempt = root / "staging", root / "attempt"
            staging.mkdir()
            attempt.mkdir()
            calls = []

            def infer(package, entry, image, inputs, weight, output, request):
                calls.append((package.name, image, request))
                if request["artifacts"] == ["enhanced_visible"]:
                    self.assertEqual(request["condition"], "llsn")
                    target = output / "preprocessed" / "001.png"
                    target.parent.mkdir(parents=True)
                    Image.new("RGB", (8, 6), (200, 180, 160)).save(target)
                    return {"samples": [{"sample_key": "001", "artifacts": {
                        "enhanced_visible": "preprocessed/001.png"}}]}
                visible = request["samples"][0]["visible"]
                self.assertTrue(visible["path"].startswith("preprocessed/"))
                self.assertEqual(visible["width"], 8)
                self.assertEqual(request["inputs"], ["visible", "infrared"])
                target = output / "fused" / "001.png"
                target.parent.mkdir(parents=True)
                Image.new("RGB", (8, 6), (120, 120, 120)).save(target)
                return {"samples": [{"sample_key": "001", "artifacts": {
                    "fused_image": "fused/001.png"}}]}

            with patch("evaluation.worker.verify_package", side_effect=[(model_dir, None),
                                                                         (preprocessor_dir, "weights/dfpir.pth")]), \
                 patch("evaluation.worker.infer_model", side_effect=infer):
                outcomes, staged, label_errors = _model_outputs(
                    SimpleNamespace(data_root=data_root), snapshot, attempt, staging)

            self.assertEqual(label_errors, {})
            self.assertEqual([item[0] for item in calls], ["preprocessor-package", "package"])
            self.assertEqual(outcomes["001"]["artifacts"].keys(),
                             {"enhanced_visible", "fused_image"})
            self.assertEqual((staged / sample["visible"]["path"]).read_bytes(), visible_path.read_bytes())
            self.assertTrue((attempt / outcomes["001"]["artifacts"]["enhanced_visible"]).is_file())
            self.assertTrue((attempt / outcomes["001"]["artifacts"]["fused_image"]).is_file())

    @patch("evaluation.ai_import.run_import_graph")
    def test_import_delegates_prompt_to_langgraph_and_keeps_schema(self, graph):
        graph.return_value = ({"weight": "checkpoint.pth", "adapter": "pass",
                               "source_edits": [], "questions": []}, "deepseek-flash")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "checkpoint.pth").touch()
            result, _ = ask_agent(root, {"name": "test", "protocols": {}})
        self.assertEqual(result["weight"], "checkpoint.pth")
        messages = graph.call_args.args[1]
        prompt = messages[0]["content"]
        self.assertIn("必须给出 source_edits", prompt)
        self.assertIn("不得按样本 ID 重建原始数据集目录路径", prompt)
        self.assertIn("describe() 必须声明原生推理所需的全部输入", prompt)
        self.assertIn("不得用源图替代辅助输入", prompt)
        self.assertIn("相对路径必须拼接 request[\"data_root\"]", prompt)
        self.assertIn("先用 list_files 核实模型包内的真实相对路径", prompt)
        self.assertIn("纯融合模型的唯一产物是 fused_image 时，必须使用通用顶层输入/产物声明", prompt)
        self.assertIn("验证数据集的类别、标签和训练来源不得写成模型兼容范围限制", prompt)
        self.assertIn("加载前用 os.path.isfile 验证路径", prompt)
        self.assertIn("不要统一转成 RGB", prompt)
        self.assertIn("不得重复已失败的行为", prompt)
        self.assertIn("必须沿逐图 forward 的调用链递归跟踪", prompt)
        self.assertIn("search_source", prompt)

    @patch("evaluation.ai_import.run_import_graph")
    def test_generic_import_prompt_combines_optional_user_description_and_training(self, graph):
        training = {"status": "declared", "datasets": [{"dataset_id": "m3fd", "split": "train"}]}
        graph.return_value = ({
            "weight": "checkpoint.pth", "evidence": ["test.py:1 entrypoint"],
            "dependencies": [], "source_edits": [],
            "adapter": "def describe(): return {}\\ndef infer(request): return {'samples': []}\\n",
            "questions": [],
        }, "deepseek-flash")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "checkpoint.pth").touch()
            (root / "model").mkdir()
            (root / "model" / "router.py").write_text(
                "def forward(logits):\n    return torch.randn_like(logits)\n", encoding="utf-8")
            ask_agent(root, {"name": "native model", "protocols": {"m3fd": {}},
                             "training": training, "notes": "test.py 中的 evaluate() 是入口。"})

        messages = graph.call_args.args[1]
        self.assertNotIn("MTFusion", messages[0]["content"])
        self.assertNotIn("CLIP", messages[0]["content"])
        self.assertNotIn("SAM", messages[0]["content"])
        self.assertNotIn("vis_sam", messages[0]["content"])
        self.assertIn("依据源码证据复现原测试流程中的模块状态切换", messages[0]["content"])
        self.assertIn("若模型前向可达的源码在 eval() 下仍执行随机算子", messages[0]["content"])
        self.assertIn("沿逐图 forward 的调用链递归跟踪项目内导入的自定义模块", messages[0]["content"])
        self.assertIn("只有沿完整调用链核实未执行随机算子后", messages[0]["content"])
        self.assertIn("不要只在整个批次开始时设置一次全局 seed", messages[0]["content"])
        self.assertIn("request 是 Python 字典", messages[0]["content"])
        self.assertIn('request["device"]', messages[0]["content"])
        self.assertIn('request["weight_path"] 这个挂载文件路径加载', messages[0]["content"])
        self.assertIn("不得假定 cuda:0", messages[0]["content"])
        self.assertIn('.cuda() 应改为 .to(request["device"])', messages[0]["content"])
        self.assertIn("模型权重只能从模型包或已声明的本地路径读取", messages[0]["content"])
        self.assertIn("不得包含下划线、空格或路径分隔符", messages[0]["content"])
        self.assertIn("before 片段必须在 path 文件中唯一命中一次", messages[0]["content"])
        self.assertIn("user_description", messages[1]["content"])
        user_prompt = json.loads(messages[1]["content"])
        self.assertEqual(user_prompt["training"], training)
        self.assertEqual(user_prompt["user_description"], "test.py 中的 evaluate() 是入口。")
        self.assertTrue(any("model/router.py:2" in hit
                            for hit in user_prompt["source_random_candidates"]))
        self.assertEqual(len(user_prompt["few_shot_examples"]), 2)
        self.assertIn("source_facts", user_prompt["few_shot_examples"][0])
        self.assertIn("adapter", user_prompt["few_shot_examples"][0])

    def test_few_shot_retrieval_prioritizes_matching_source_patterns(self):
        from evaluation.import_examples import select_import_examples

        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "test.py").write_text(
                "import cv2\ncv2.imread(path, cv2.IMREAD_GRAYSCALE)\n"
                "model.load_state_dict(torch.load(weight))\n", encoding="utf-8")
            selected = select_import_examples(project)
        self.assertEqual(selected[0]["id"], "paired-gray-state-dict")

    def test_few_shot_retrieval_prioritizes_config_and_color_restoration_patterns(self):
        from evaluation.import_examples import select_import_examples

        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "test.py").write_text(
                "import option.options as option\n"
                "opt = option.parse(args.opt, is_train=False)\n"
                "resume_state = torch.load(opt['path']['resume_state'])\n"
                "ir = Image.open(path).convert('L').convert('RGB')\n"
                "vis = RGB2YCbCr(Image.open(path).convert('RGB'))\n"
                "ir = F.pad(ir, (16,) * 4, mode='reflect')\n"
                "common_part, upper_part, lower_part, fusion_part = model(ir, vis)\n"
                "return common_part, upper_part, lower_part, fusion_part\n"
                "result = YCbCr2RGB(fusion_part, cb, cr)\n", encoding="utf-8")
            selected = select_import_examples(project)
        self.assertEqual(selected[0]["id"], "config-ycbcr-multi-output")

    def test_few_shot_retrieval_prioritizes_emma_gray_rgb_ycbcr_and_tiling_pattern(self):
        from evaluation.import_examples import select_import_examples

        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "test.py").write_text(
                "from utils import image_read_cv2\n"
                "ir = image_read_cv2(path, 'GRAY')\n"
                "gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)\n"
                "visible = image_read_cv2(path, 'RGB')\n"
                "rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)\n"
                "y, cb, cr = RGB2YCbCr(visible)\n"
                "h1 = h - h % 32\nw1 = w - w % 32\n"
                "fused_temp = np.zeros((h, w))\n"
                "model.load_state_dict(torch.load(weight))\n",
                encoding="utf-8",
            )
            selected = select_import_examples(project)
        self.assertEqual(selected[0]["id"], "mmif-emma-gray-rgb-ycbcr-tiling")
        self.assertTrue(any("one-channel" in fact for fact in selected[0]["source_facts"]))

    def test_few_shot_retrieval_includes_nested_stochastic_routing_example(self):
        from evaluation.import_examples import select_import_examples

        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "test.py").write_text(
                "from model.AdaFusion import AdaFusion\n"
                "model = AdaFusion().eval()\nmodel(visible, infrared)\n"
                "visible = Image.open(path).convert('RGB')\n"
                "model.load_state_dict(torch.load(weight)['model'])\n", encoding="utf-8")
            model = project / "model"
            model.mkdir()
            (model / "router.py").write_text(
                "class RoutingFunction:\n"
                "    def forward(self, logits):\n"
                "        noise = torch.randn_like(logits)\n", encoding="utf-8")
            selected = select_import_examples(project)
        stochastic = next(item for item in selected
                          if item["id"] == "paired-rgb-nested-checkpoint")
        self.assertTrue(any("RoutingFunction.forward" in fact
                            for fact in stochastic["source_facts"]))

    def test_source_random_scan_and_react_search_find_nested_rng(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "nested" / "router.py"
            source.parent.mkdir()
            source.write_text("def forward(logits):\n    return torch.randn_like(logits)\n",
                              encoding="utf-8")
            self.assertTrue(any("nested/router.py:2" in hit
                                for hit in _source_random_candidates(root)))
            result = _search_source(root, ["nested/router.py"], "randn_like")
            self.assertIn("nested/router.py:2", "\n".join(result))

    @patch("evaluation.ai_jobs.load_manifest")
    def test_unknown_training_provenance_allows_import_and_comparison(self, load_manifest):
        from evaluation.ai_jobs import import_payload

        load_manifest.return_value = {"protocol": {"allowed_metrics": ["fusion"]}}
        result = import_payload(object(), {
            "name": "external checkpoint with unknown training set",
            "training": {"status": "unknown", "datasets": []},
            "smoke": [{"dataset_id": "m3fd", "scope": "val", "sample_ids": ["00048"],
                       "metrics": ["en"], "device": "cpu"}],
        })
        self.assertEqual(result["training"]["status"], "unknown")
        snapshot = {"dataset_id": "m3fd", "scope": "val", "model": {"training": result["training"]}}
        self.assertEqual(training_facts(snapshot)["fusion"]["relation"], "unknown")
        self.assertEqual(training_facts(snapshot)["fusion"]["category"], "unknown")
        self.assertEqual(comparison_training_signature(snapshot, False)[0][0], "unknown")

    def test_training_source_follows_frozen_weight(self):
        declaration = training_declaration({"status": "declared", "datasets": [
            {"dataset_id": "fmb", "split": "train"}]}, "abc")
        run = {"dataset_id": "fmb", "scope": "val", "model": {"training": declaration}}
        self.assertEqual(training_facts(run)["fusion"]["relation"], "same_domain")
        self.assertEqual(training_facts(run)["fusion"]["category"], "same_dataset_different_split")
        self.assertEqual(training_facts(run)["fusion"]["weight_sha256"], "abc")
        self.assertEqual(training_facts(run | {"condition": "blur"})["fusion"]["relation"],
                         "same_source_degradation")
        same_split = training_facts(run | {"scope": "train"})["fusion"]
        self.assertEqual(same_split["category"], "same_dataset_same_split")
        self.assertTrue(same_split["possible_overlap"])

    def test_cross_dataset_generalization_and_pixel_average_are_descriptive(self):
        cross_dataset = {"dataset_id": "m3fd", "scope": "test", "model": {
            "training": {"status": "declared", "datasets": [{"dataset_id": "fmb", "split": "train"}]}}}
        self.assertEqual(training_facts(cross_dataset)["fusion"]["category"],
                         "different_dataset_generalization")
        pixel = {"dataset_id": "m3fd", "scope": "test", "model": {
            "package": "pixel_average", "weight_sha256": None}}
        self.assertEqual(training_facts(pixel)["fusion"]["category"], "untrained")

    def test_generalization_profile_is_descriptive_and_never_changes_evaluation_eligibility(self):
        declaration = training_declaration({"status": "unknown", "datasets": [],
                                            "evaluation_profile": "generalization"}, "checkpoint")
        run = {"dataset_id": "m3fd", "scope": "test", "model": {"training": declaration}}
        fact = training_facts(run)["fusion"]
        self.assertEqual(fact["evaluation_profile"], "generalization")
        self.assertEqual(fact["category"], "declared_generalization")
        self.assertEqual(fact["category_label"], "泛化性方法（训练来源不作准入限制）")
        self.assertEqual(comparison_training_signature(run, False)[0][0], "declared_generalization")
        # Unknown or cross-source provenance is not an input to run planning.
        self.assertEqual(declaration["status"], "unknown")

    def test_comparison_ranks_unknown_and_cross_dataset_training_by_test_protocol(self):
        from evaluation.comparison import compare

        class FakeReview:
            def __init__(self, identifier, score, training):
                self.info = {"id": identifier, "source": "main", "status": "SUCCEEDED",
                             "model_name": identifier, "dataset_id": "m3fd", "scope": "val",
                             "condition": None, "task_protocol": None}
                self.snapshot = {"protocol_version": 3, "dataset_id": "m3fd", "dataset_version": "v1",
                                 "manifest_sha256": "a" * 64, "scope": "val", "condition": None,
                                 "samples": [{"sample_key": "00048"}],
                                 "metrics": [{"id": "en"}], "metric_runtime": {"numpy": "2.0"},
                                 "model": {"name": identifier, "training": training}}
                self._row = {"metric": "en", "condition": "", "device": "cpu", "mean": score,
                             "planned_count": 1, "finite_count": 1, "success_count": 1,
                             "failed_count": 0, "undefined_count": 0, "infinite_count": 0}

            def summary(self):
                return {"rows": [self._row], "tasks": {}}

        unknown = {"status": "unknown", "datasets": []}
        cross = {"status": "declared", "datasets": [{"dataset_id": "fmb", "split": "train"}]}
        result = compare([FakeReview("unknown", 5.0, unknown), FakeReview("generalization", 6.0, cross)],
                         "en", "", strict_training=True)
        self.assertEqual([item["rank"] for item in result["runs"]], [2, 1])
        self.assertEqual(len({item["group"] for item in result["runs"]}), 1)
        self.assertEqual(result["runs"][0]["training"]["fusion"]["category"], "unknown")
        self.assertEqual(result["runs"][1]["training"]["fusion"]["category"],
                         "different_dataset_generalization")

    def test_model_catalog_marks_unknown_checkpoints_and_pixel_average_without_gating(self):
        checkpoint = with_configured_training({"name": "AdaFusion", "package": "adafusion",
                                               "weight_sha256": "abc", "code_sha256": "def"})
        self.assertEqual(checkpoint["training"]["status"], "unknown")
        pixel = with_configured_training({"name": "Pixel average", "package": "pixel_average",
                                          "weight_sha256": None, "code_sha256": "ghi"})
        self.assertEqual(pixel["training"]["status"], "untrained")

    def test_operator_training_declarations_bind_checkpoint_sha_and_downstream_image_domain(self):
        declarations = {
            "abc": {"status": "declared", "role": "fusion", "input_domain": "source_pair",
                    "datasets": [{"dataset_id": "ddl-12", "task": "image_fusion"}]},
            "def": {"status": "declared", "role": "downstream_baseline", "input_domain": "fused_image",
                    "datasets": [{"dataset_id": "m3fd", "task": "object_detection_on_fused_images"}]},
        }
        with TemporaryDirectory() as folder:
            path = Path(folder) / "declarations.json"
            path.write_text(json.dumps(declarations), encoding="utf-8")
            with patch.dict("os.environ", {"IVIF_TRAINING_DECLARATIONS": str(path)}):
                fusion = with_configured_training({"package": "adafusion", "weight_sha256": "abc",
                                                   "code_sha256": "source"})["training"]
                detector = with_configured_training({"package": "m3fd-yolo", "weight_sha256": "def",
                                                     "code_sha256": "source"})["training"]
        self.assertEqual(fusion["datasets"][0]["dataset_id"], "ddl-12")
        self.assertEqual(fusion["role"], "fusion")
        self.assertEqual(fusion["input_domain"], "source_pair")
        self.assertEqual(detector["role"], "downstream_baseline")
        self.assertEqual(detector["input_domain"], "fused_image")
        self.assertEqual(detector["datasets"][0]["task"], "object_detection_on_fused_images")

    def test_downstream_training_declaration_requires_fused_image_domain(self):
        with self.assertRaisesRegex(RunInputError, "fused_image"):
            training_declaration({"status": "declared", "role": "downstream_baseline",
                                  "input_domain": "source_pair", "datasets": [{"dataset_id": "m3fd"}]}, "abc")

    def test_bundled_production_training_declarations_match_weight_hashes(self):
        hashes = {
            "adafusion": ("0d31fa0f1f3b7fa3a4c62a8f7bdc2235dd0758467c3ef25ba2bb4fcf6f50e994", ["ddl-12"]),
            "mtfusion": ("0fd3db65ac8cd5c9ba1669a7e58c33996f900b036d2390293ad07971cc54abb7",
                         ["fmb", "m3fd", "rgbt-cc"]),
            "m3fd-yolo": ("85445603df409e04cd3aa4c99efd810de150a732c052e9d700cf759675b70d23", ["m3fd"]),
            "fmb-segformer": ("d83480499775322661ceb9615eb7e4c50c419fd935eb8e5e90647fd28d3e65c0", ["fmb"]),
            "msrs-segformer": ("3f02353df08eb031e63d47a0b919e4354f100a1684549c05d0cf132d8d44f10e", ["msrs"]),
        }
        with patch.dict("os.environ", {}, clear=True):
            declared = {name: with_configured_training({"package": name, "weight_sha256": digest,
                                                        "code_sha256": "source"})["training"]
                        for name, (digest, _) in hashes.items()}
        for name, (_, datasets) in hashes.items():
            self.assertEqual([row["dataset_id"] for row in declared[name]["datasets"]], datasets)
            self.assertEqual(declared[name]["status"], "declared")
        self.assertEqual(declared["adafusion"]["role"], "fusion")
        self.assertEqual(declared["mtfusion"]["role"], "fusion")
        for name in ("m3fd-yolo", "fmb-segformer", "msrs-segformer"):
            self.assertEqual(declared[name]["role"], "downstream_baseline")
            self.assertEqual(declared[name]["input_domain"], "fused_image")

    def test_link_and_traversal_are_rejected_in_archives(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with ZipFile(root / "example.zip", "w") as archive:
                archive.writestr("../outside.py", "print('outside')")
            with self.assertRaises(RunInputError):
                extract(root / "example.zip", root / "source")
            self.assertFalse((root / "outside.py").exists())

    def test_candidate_weight_copy_supports_hardlink_or_safe_copy_fallback(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.mkdir()
            (source / "adapter.py").write_text("pass\n", encoding="utf-8")
            (source / "model.pth").write_bytes(b"checkpoint-bytes")
            destination = root / "package-source"
            _copy_candidate_source(source, destination)
            self.assertEqual((destination / "adapter.py").read_text(encoding="utf-8"), "pass\n")
            self.assertEqual((destination / "model.pth").read_bytes(), b"checkpoint-bytes")

    def test_adapter_entrypoints_are_checked_before_runtime_smoke(self):
        with self.assertRaisesRegex(RunInputError, "缺少 infer"):
            _validate_adapter_entrypoints("def describe(): return {}\n")
        _validate_adapter_entrypoints(
            "def describe(): return {}\ndef infer(request): return {'samples': []}\n"
        )

    def test_evidence_cannot_claim_required_source_edit_while_omitting_edits(self):
        with self.assertRaisesRegex(RunInputError, "source_edits 为空"):
            _validate_source_edit_consistency([
                "modules.py: semantic inject must be restored with a source_edit"
            ], [])
        with self.assertRaisesRegex(RunInputError, "用户约束明确要求源码改动"):
            _validate_source_edit_consistency([], [], "必须 source_edits 修改 encoder.py")
        _validate_source_edit_consistency(["models.py: compatible local weights"], [])
        _validate_source_edit_consistency(["source_edit required"], [
            {"path": "models.py", "before": "old", "after": "new"}
        ])

    @patch("evaluation.ai_analysis.chat")
    def test_invalid_evidence_is_retried(self, chat):
        chat.side_effect = [
            ({"content": '{"findings":[{"claim":"领先","evidence_ids":["e9"]}],"tradeoffs":[],"limitations":[]}'}, "deepseek"),
            ({"content": '{"findings":[{"claim":"较高","evidence_ids":["e1"]}],"tradeoffs":[],"limitations":[]}'}, "deepseek"),
        ]
        facts = {"runs": [{"id": "run", "source": "main"}], "ours": None,
                 "evidence": {"e1": {"kind": "metric", "row": {"mean": 3}}}}
        self.assertEqual(analyze(facts)["report"]["findings"][0]["claim"], "较高")
        self.assertEqual(chat.call_count, 2)
