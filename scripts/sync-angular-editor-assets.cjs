const fs = require('node:fs');
const path = require('node:path');

const packageDir = path.dirname(require.resolve('@kolkov/angular-editor/package.json'));
const outputDir = path.join(__dirname, '..', 'src', '.generated', 'angular-editor');

function copyFile(source, destination) {
    const content = fs.readFileSync(source);
    if (fs.existsSync(destination) && fs.readFileSync(destination).equals(content)) {
        return;
    }
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.writeFileSync(destination, content);
}

function syncDirectory(source, destination, additionalFiles = {}) {
    fs.mkdirSync(destination, { recursive: true });
    const entries = fs.readdirSync(source, { withFileTypes: true });
    for (const entry of entries) {
        const sourcePath = path.join(source, entry.name);
        const destinationPath = path.join(destination, entry.name);
        if (entry.isDirectory()) {
            syncDirectory(sourcePath, destinationPath);
        } else {
            copyFile(sourcePath, destinationPath);
        }
    }
    for (const [name, sourcePath] of Object.entries(additionalFiles)) {
        copyFile(sourcePath, path.join(destination, name));
    }
    for (const name of fs.readdirSync(destination)) {
        if (!entries.some(entry => entry.name === name) && !Object.hasOwn(additionalFiles, name)) {
            fs.rmSync(path.join(destination, name), { recursive: true, force: true });
        }
    }
}

copyFile(path.join(packageDir, 'themes', 'default.scss'), path.join(outputDir, 'default.scss'));
syncDirectory(path.join(packageDir, 'assets', 'icons'), path.join(outputDir, 'icons'), {
    LICENSE: path.join(packageDir, 'LICENSE')
});
