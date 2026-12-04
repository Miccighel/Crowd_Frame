const fs = require('node:fs');
const path = require('node:path');

const buildFolder = path.resolve(__dirname, '..', 'data', 'build');
const taskFiles = [
    'dimensions.json',
    'hits.json',
    'instructions_evaluation.json',
    'instructions_general.json',
    'questionnaires.json',
    'search_engine.json',
    'task.json',
    'workers.json'
];

let valid = true;

for (const filename of taskFiles) {
    try {
        JSON.parse(fs.readFileSync(path.join(buildFolder, 'task', filename), 'utf8'));
    } catch (error) {
        const file = `data/build/task/${filename}`;
        if (error.code === 'ENOENT') console.error(`Missing ${file}.`);
        else if (error instanceof SyntaxError) console.error(`Invalid JSON in ${file}.`);
        else console.error(`Could not read ${file}.`);
        valid = false;
    }
}

for (const file of ['environments/environment.ts', 'skeleton/document.ts', 'skeleton/goldChecker.ts']) {
    if (!fs.existsSync(path.join(buildFolder, file))) {
        console.error(`Missing data/build/${file}. Prepare your test batch with init.py.`);
        valid = false;
    }
}

if (!valid) process.exitCode = 1;
