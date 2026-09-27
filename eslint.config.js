const eslint = require('@eslint/js');
const { defineConfig } = require('eslint/config');
const tseslint = require('typescript-eslint');
const angular = require('angular-eslint');

module.exports = defineConfig([
    {
        files: ['src/**/*.ts'],
        extends: [eslint.configs.recommended, tseslint.configs.base],
        processor: angular.processInlineTemplates,
        rules: {
            'no-case-declarations': 'off',
            'no-empty': 'off',
            'no-extra-boolean-cast': 'off',
            'no-prototype-builtins': 'off',
            'no-undef': 'off',
            'no-unused-vars': 'off',
            'no-useless-assignment': 'off',
            'no-useless-escape': 'off',
            'preserve-caught-error': 'off'
        }
    },
    {
        files: ['src/**/*.html'],
        extends: [angular.configs.templateRecommended],
        rules: {
            '@angular-eslint/template/eqeqeq': 'off'
        }
    }
]);
