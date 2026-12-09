// Preflight for `npm test`: the dashboard tests import .ts sources, which
// needs a Node built with TypeScript support (process.features.typescript).
// Some system packages (e.g. Ubuntu's node 22.22.1) are built without it, and
// then every test file dies with ERR_NO_TYPESCRIPT. Say so in one line instead.
import { fileURLToPath } from 'node:url';

export function typeScriptProblem(features = process.features, version = process.version) {
  if (features.typescript) return null;
  return (
    `Node ${version} no tiene soporte de TypeScript (process.features.typescript = ${features.typescript}). ` +
    'Los tests del dashboard necesitan Node 22.12 o posterior con --experimental-strip-types; ' +
    'con el Node del sistema usa, por ejemplo, PATH=$HOME/.local/opt/node22/bin:$PATH npm test.'
  );
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const problem = typeScriptProblem();
  if (problem) {
    console.error(problem);
    process.exit(1);
  }
}
