// docs/work は履歴、decisions は当時の判断を保つため検査しない。
// 生成された英語の frontend README は日本語の文章規則から除く。
// その他の規則は、承認した6種類に絞るため無効にする。
const preset = require('textlint-rule-preset-ja-technical-writing');
const rules = Object.fromEntries(Object.keys(preset.rules).map((name) => [name, false]));
Object.assign(rules, {
  'sentence-length': { max: 100 },
  'max-ten': { max: 3 },
  'max-kanji-continuous-len': { max: 6 },
  'no-doubled-joshi': true,
  'no-mix-dearu-desumasu': { preferInHeader: 'である', preferInBody: 'である', preferInList: 'である' },
  'no-exclamation-question-mark': true,
});
module.exports = { rules: { 'preset-ja-technical-writing': rules } };
