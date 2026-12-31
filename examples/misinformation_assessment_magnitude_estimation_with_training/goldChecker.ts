export class GoldChecker {

    static performGoldCheck(goldConfiguration: Array<Object>, taskType = null) {
        const estimates = new Map<string, number>()

        for (const element of goldConfiguration) {
            const id = element["document"]["id"]
            const field = id.startsWith("GOLD_LINE_") ? "length_value" : "truthfulness_value"
            estimates.set(id, element["answers"][field])
        }

        const training = estimates.get("GOLD_LINE_LOW") < estimates.get("GOLD_LINE_MEDIUM") &&
            estimates.get("GOLD_LINE_MEDIUM") < estimates.get("GOLD_LINE_HIGH")

        if (taskType == "Training") return [training]

        return [training, estimates.get("GOLD_LOW") < estimates.get("GOLD_HIGH")]
    }

}
