import type {Question} from "../../../models/skeleton/questionnaires/question";
import {matchesNumericQuestionAnswer, type QNode, type Questionnaire} from "../../../models/skeleton/questionnaires/questionnaire";

export type QuestionnaireAnswer = string | number | Record<number, boolean>;

export interface ChatQuestion {
    question: Question;
    field: string;
    text: string;
    heading?: string;
    freeText?: boolean;
}

export function buildChatQuestions(questionnaire: Questionnaire, answers?: Record<string, QuestionnaireAnswer>): ChatQuestion[] {
    if (!answers) return questionnaire.questions.map(question => ({
        question, field: question.name + "_answer", text: question.text,
    }));

    const questions: ChatQuestion[] = [];
    const matchesDependency = (target: QNode | undefined, needed: QNode["needed"]): boolean => {
        if (!target) return false;
        const value = answers[(target.nameFull ?? target.name) + "_answer"];
        if (value == null || value === "") return false;
        if (target.type === "number") return matchesNumericQuestionAnswer(value, needed);
        if (target.type === "list") {
            return typeof value === "object" && !!target.answers?.some((label, index) => label === needed && value[index]);
        }
        return value === needed;
    };
    const visit = (node: QNode, targets: Map<string, QNode>) => {
        if (node.dependant && !matchesDependency(targets.get(node.target), node.needed)) return;

        const name = node.nameFull ?? node.name;
        const field = name + "_answer";
        const question = questionnaire.questions.find(item => item.nameFull === name);
        if (question && node.type !== "section") {
            questions.push({question, field, text: node.text});
            if (question.freeText) {
                questions.push({
                    question, field: name + "_free_text", freeText: true,
                    text: "Additional details for " + node.text,
                });
            }
        }

        if (node.repeat) questionnaire.updateRepeatBranches(node, Number(answers[field] ?? 0));
        if (node.name) targets.set(node.name, node);
        const firstChild = questions.length;
        node.questions?.forEach(child => visit(child, node.repeat ? new Map(targets) : targets));
        if (node.type === "section" && node.text && questions[firstChild]) {
            const item = questions[firstChild];
            item.heading = [node.text, item.heading].filter(Boolean).join("<br>");
        }
    };

    const targets = new Map<string, QNode>();
    questionnaire.treeCut.questions?.forEach(node => visit(node, targets));
    return questions;
}
