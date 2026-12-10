// HBL 演示：一次性 CLI 工具。第一个参数决定动作。
const action = process.argv[2] || 'echo';
const text = process.argv[3] || '';

if (action === 'upper') {
  console.log(text.toUpperCase());
} else {
  console.log(text);
}
