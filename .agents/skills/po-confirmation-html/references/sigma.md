# シグマが作成・照合を担当する場合

共通の様式と点検には[SKILL.md](../SKILL.md)を使う。この文書ではシグマの読み取り経路と引き渡しを定める。

## 一次資料の読み取り

- Issue本文とコメントは[Issue準備のシグマ手順](../../issue-preparation/references/sigma.md)に従い、必要な本文・コメントを取得して読み戻す。
- GitHub Projectsを読む必要がある場合は、[共通のProjects取得手順](../../issue-preparation/references/project-reading.md)に従う。PROJECTS_PATとGitHub公式リモートMCPだけを使い、gh projectやapi.github.comへ切り替えない。
- 元Issue、コメント、Projectsは、この依頼で明示的に頼まれていない限り更新しない。

## 引き渡し

- シグマが作成した場合、共通の点検表と一次資料を照合してから、確認HTMLをPOへチャットで届ける。代理決断は決定済みとして伝え、事後レビューを作業再開の条件にしない。
- Codexが作成した場合は、元の一次資料と点検表を照合し、各不一致に資料とHTML上の箇所を付けてCodexへ戻す。修正後のHTMLを読み戻してからPOへ届ける。
- 作成や照合の事実を取得できない場合は、推測で完了扱いせず、取得できない証拠と影響を報告する。状態の区分は[Issueの完了確認](../../../../docs/project-workflow.md#issueの完了確認)に従い、取得失敗だけを「未確認」の理由にしない。
