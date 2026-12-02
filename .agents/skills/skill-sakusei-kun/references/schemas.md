# JSON スキーマ

スキル作成くんが使う JSON の構造である。

---

## evals.json

スキルの評価事例を定義する。スキルの `evals/evals.json` に置く。

```json
{
  "skill_name": "example-skill",
  "evals": [
    {
      "id": 1,
      "prompt": "ユーザーが実際に投げる依頼文",
      "expected_output": "期待する結果の説明",
      "files": ["evals/files/sample1.pdf"],
      "expectations": [
        "出力に X が含まれる",
        "スクリプト Y を使った"
      ]
    }
  ]
}
```

- `skill_name` は frontmatter と同じスキル名。
- `evals[].id` は重複しない整数。
- `evals[].prompt` は実行する依頼文。
- `evals[].expected_output` は成功した場合に得られる結果を人向けに書いた説明。
- `evals[].files` は任意の入力ファイル一覧。スキルのルートからの相対パスを使う。
- `evals[].expectations` は検証できる条件の一覧。

---

## history.json

改善中の版の履歴。作業領域のルートに置く。

```json
{
  "started_at": "2026-01-15T10:30:00Z",
  "skill_name": "pdf",
  "current_best": "v2",
  "iterations": [
    {
      "version": "v0",
      "parent": null,
      "expectation_pass_rate": 0.65,
      "grading_result": "baseline",
      "is_current_best": false
    },
    {
      "version": "v1",
      "parent": "v0",
      "expectation_pass_rate": 0.75,
      "grading_result": "won",
      "is_current_best": false
    },
    {
      "version": "v2",
      "parent": "v1",
      "expectation_pass_rate": 0.85,
      "grading_result": "won",
      "is_current_best": true
    }
  ]
}
```

- `started_at` は改善を始めた時刻（ISO 形式）。
- `skill_name` は改善するスキル名。`current_best` は現在の最良版。
- `iterations[].version` は版の識別子。`iterations[].parent` は元となった版。
- `iterations[].expectation_pass_rate` は採点での合格率。
- `iterations[].grading_result` は `baseline`、`won`、`lost`、`tie` のいずれか。
- `iterations[].is_current_best` は現在の最良版かどうか。

---

## grading.json

採点担当の出力。`<run-dir>/grading.json` に置く。

```json
{
  "expectations": [
    {
      "text": "出力に John Smith の氏名が含まれる",
      "passed": true,
      "evidence": "実行記録の手順3に「抽出した氏名は John Smith、Sarah Johnson」とある"
    },
    {
      "text": "表計算ファイルのセル B10 に SUM の式がある",
      "passed": false,
      "evidence": "表計算ファイルは作られず、テキストファイルが出力された。"
    }
  ],
  "summary": {
    "passed": 2,
    "failed": 1,
    "total": 3,
    "pass_rate": 0.67
  },
  "execution_metrics": {
    "tool_calls": {
      "Read": 5,
      "Write": 2,
      "Bash": 8
    },
    "total_tool_calls": 15,
    "total_steps": 6,
    "errors_encountered": 0,
    "output_chars": 12450,
    "transcript_chars": 3200
  },
  "timing": {
    "executor_duration_seconds": 165.0,
    "grader_duration_seconds": 26.0,
    "total_duration_seconds": 191.0
  },
  "claims": [
    {
      "claim": "フォームに入力可能な欄が12個ある",
      "type": "factual",
      "verified": true,
      "evidence": "field_info.json に12個の欄がある"
    }
  ],
  "user_notes_summary": {
    "uncertainties": ["2023年のデータを使ったため、古い可能性がある"],
    "needs_review": [],
    "workarounds": ["入力できない欄には文字を重ねて表示した"]
  },
  "eval_feedback": {
    "suggestions": [
      {
        "assertion": "出力に John Smith の氏名が含まれる",
        "reason": "架空の文書に名前が載っていても通る"
      }
    ],
    "overall": "条件は存在を調べているが、正しさまでは見ていない。"
  }
}
```

- `expectations[]` は根拠を伴う条件ごとの採点。`summary` は合格・不合格の集計。
- `execution_metrics` は実行担当の `metrics.json` の道具使用数や出力の大きさ。
- `timing` は `timing.json` にある実時間。
- `claims` は出力から拾い、検証した主張。
- `user_notes_summary` は実行担当が挙げた問題。
- `eval_feedback` は指摘する価値のある問題を見つけた場合だけ入れる評価の改善案。

---

## metrics.json

実行担当の出力。`<run-dir>/outputs/metrics.json` に置く。

```json
{
  "tool_calls": {
    "Read": 5,
    "Write": 2,
    "Bash": 8,
    "Edit": 1,
    "Glob": 2,
    "Grep": 0
  },
  "total_tool_calls": 18,
  "total_steps": 6,
  "files_created": ["filled_form.pdf", "field_values.json"],
  "errors_encountered": 0,
  "output_chars": 12450,
  "transcript_chars": 3200
}
```

- `tool_calls` は道具の種類ごとの呼び出し数。`total_tool_calls` は合計。
- `total_steps` は主な実行工程の数。`files_created` は出力したファイル。
- `errors_encountered` は実行中のエラー数。
- `output_chars` は全出力ファイルの合計文字数。`transcript_chars` は実行記録の文字数。

---

## timing.json

実行にかかった実時間。`<run-dir>/timing.json` に置く。

サブエージェントの完了通知から `total_tokens` と `duration_ms` をその場で保存する。通知以外に保存されず、後から拾えない値である。

```json
{
  "total_tokens": 84852,
  "duration_ms": 23332,
  "total_duration_seconds": 23.3,
  "executor_start": "2026-01-15T10:30:00Z",
  "executor_end": "2026-01-15T10:32:45Z",
  "executor_duration_seconds": 165.0,
  "grader_start": "2026-01-15T10:32:46Z",
  "grader_end": "2026-01-15T10:33:12Z",
  "grader_duration_seconds": 26.0
}
```

---

## benchmark.json

測定結果。`benchmarks/<timestamp>/benchmark.json` に置く。

```json
{
  "metadata": {
    "skill_name": "pdf",
    "skill_path": "/path/to/pdf",
    "executor_model": "claude-sonnet-4-20250514",
    "analyzer_model": "most-capable-model",
    "timestamp": "2026-01-15T10:30:00Z",
    "evals_run": [1, 2, 3],
    "runs_per_configuration": 3
  },

  "runs": [
    {
      "eval_id": 1,
      "eval_name": "Ocean",
      "configuration": "with_skill",
      "run_number": 1,
      "result": {
        "pass_rate": 0.85,
        "passed": 6,
        "failed": 1,
        "total": 7,
        "time_seconds": 42.5,
        "tokens": 3800,
        "tool_calls": 18,
        "errors": 0
      },
      "expectations": [
        {"text": "...", "passed": true, "evidence": "..."}
      ],
      "notes": [
        "2023年のデータを使ったため、古い可能性がある",
        "入力できない欄には文字を重ねて表示した"
      ]
    }
  ],

  "run_summary": {
    "with_skill": {
      "pass_rate": {"mean": 0.85, "stddev": 0.05, "min": 0.80, "max": 0.90},
      "time_seconds": {"mean": 45.0, "stddev": 12.0, "min": 32.0, "max": 58.0},
      "tokens": {"mean": 3800, "stddev": 400, "min": 3200, "max": 4100}
    },
    "without_skill": {
      "pass_rate": {"mean": 0.35, "stddev": 0.08, "min": 0.28, "max": 0.45},
      "time_seconds": {"mean": 32.0, "stddev": 8.0, "min": 24.0, "max": 42.0},
      "tokens": {"mean": 2100, "stddev": 300, "min": 1800, "max": 2500}
    },
    "delta": {
      "pass_rate": "+0.50",
      "time_seconds": "+13.0",
      "tokens": "+1700"
    }
  },

  "notes": [
    "「出力は PDF」の条件は両方で100%通るため、スキルの効果を判別できないかもしれない",
    "事例3は50% ± 40%とばらつきが大きい。実行が不安定か、モデルに依存する可能性がある",
    "スキルなしの実行は毎回、表を抽出する条件を満たせなかった",
    "スキルありでは平均13秒長くなり、合格率が50ポイント上がった"
  ]
}
```

- `metadata` は測定の情報。`skill_name` はスキル名、`timestamp` は測定時刻、`evals_run` は評価事例の識別子または名前、`runs_per_configuration` は構成ごとの実行回数。
- `runs[]` は実行ごとの結果。`eval_id` は数値の識別子、`eval_name` は表示用の名前、`run_number` は実行の通し番号。`configuration` は `"with_skill"` または `"without_skill"` とする。ビューアがこの値で分類し色を付ける。`result` の中に `pass_rate`、`passed`、`total`、`time_seconds`、`tokens`、`errors` などを入れる。
- `run_summary` は構成ごとの統計。`with_skill` と `without_skill` では、`pass_rate`、`time_seconds`、`tokens` それぞれの `mean` と `stddev` を記録する。`delta` には `"+0.50"`、`"+13.0"`、`"+1700"` のような差分文字列を入れる。
- `notes` は分析担当の所見。

ビューアはこの項目名をそのまま使う。たとえば `configuration` を `config` に変えたり、`pass_rate` を `result` の外に出したりすると、表示は空または0になる。手作業で作る場合もこの構造に従う。

---

## comparison.json

版を伏せた比較の出力。`<grading-dir>/comparison-N.json` に置く。

```json
{
  "winner": "A",
  "reasoning": "A は必要な欄がすべて揃い、書式も整っている。B は日付欄がなく、書式が揃っていない。",
  "rubric": {
    "A": {
      "content": {
        "correctness": 5,
        "completeness": 5,
        "accuracy": 4
      },
      "structure": {
        "organization": 4,
        "formatting": 5,
        "usability": 4
      },
      "content_score": 4.7,
      "structure_score": 4.3,
      "overall_score": 9.0
    },
    "B": {
      "content": {
        "correctness": 3,
        "completeness": 2,
        "accuracy": 3
      },
      "structure": {
        "organization": 3,
        "formatting": 2,
        "usability": 3
      },
      "content_score": 2.7,
      "structure_score": 2.7,
      "overall_score": 5.4
    }
  },
  "output_quality": {
    "A": {
      "score": 9,
      "strengths": ["必要な内容が揃っている", "書式が整っている", "すべての欄がある"],
      "weaknesses": ["見出しの書式に軽い不一致がある"]
    },
    "B": {
      "score": 5,
      "strengths": ["出力が読みやすい", "基本の構造が正しい"],
      "weaknesses": ["日付欄がない", "書式が揃っていない", "データの抽出が一部にとどまる"]
    }
  },
  "expectation_results": {
    "A": {
      "passed": 4,
      "total": 5,
      "pass_rate": 0.80,
      "details": [
        {"text": "出力に氏名がある", "passed": true}
      ]
    },
    "B": {
      "passed": 3,
      "total": 5,
      "pass_rate": 0.60,
      "details": [
        {"text": "出力に氏名がある", "passed": true}
      ]
    }
  }
}
```

---

## analysis.json

比較後の分析。`<grading-dir>/analysis.json` に置く。

```json
{
  "comparison_summary": {
    "winner": "A",
    "winner_skill": "path/to/winner/skill",
    "loser_skill": "path/to/loser/skill",
    "comparator_reasoning": "比較担当が優れている方を選んだ理由の要約"
  },
  "winner_strengths": [
    "複数ページの文書を扱う手順が明確",
    "付属の検証スクリプトが書式の誤りを検出した"
  ],
  "loser_weaknesses": [
    "「文書を適切に処理する」が曖昧で、処理が揃わなかった",
    "検証スクリプトがなく、即席の方法で代用した"
  ],
  "instruction_following": {
    "winner": {
      "score": 9,
      "issues": ["任意のログ記録を飛ばした"]
    },
    "loser": {
      "score": 6,
      "issues": [
        "スキルの書式ひな形を使わなかった",
        "手順3に沿わず、別の方法を作った"
      ]
    }
  },
  "improvement_suggestions": [
    {
      "priority": "high",
      "category": "instructions",
      "suggestion": "「文書を適切に処理する」を明示的な手順に置き換える",
      "expected_impact": "処理を不揃いにした曖昧さが解消される"
    }
  ],
  "transcript_insights": {
    "winner_execution_pattern": "スキルを読み、5段階の手順に従って検証スクリプトを使った",
    "loser_execution_pattern": "スキルを読んだが進め方が分からず、3つの方法を試した"
  }
}
```
