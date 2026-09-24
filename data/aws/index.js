const { DynamoDBClient, PutItemCommand, UpdateItemCommand } = require("@aws-sdk/client-dynamodb");
const { marshall } = require("@aws-sdk/util-dynamodb");
const querystring = require("querystring");

exports.handler = async (event) => {
    console.log("🚀 Lambda invoked with", event.Records.length, "messages");

    const batchItemFailures = [];

    for (const msg of event.Records) {
        let data;

        try {
            let rawBody = msg.body;

            // Decode URL-encoded MessageBody if needed
            if (!rawBody.trimStart().startsWith("{")) {
                rawBody = querystring.parse(rawBody).MessageBody;
            }

            // Parse JSON payload
            data = JSON.parse(rawBody);
        } catch (error) {
            console.error("❌ Failed to parse message. Skipping.", "\nError:", error);
            continue;
        }

        // Validate routing fields and keys before writing to DynamoDB
        if (!data || typeof data !== "object" || Array.isArray(data)
            || typeof data.task !== "string" || !/^[A-Za-z0-9_.-]+$/.test(data.task)
            || typeof data.batch !== "string" || !/^[A-Za-z0-9_.-]+$/.test(data.batch)
            || `Crowd_Frame-${data.task}_${data.batch}_Logger`.length > 255
            || typeof data.worker !== "string" || !data.worker.trim() || Buffer.byteLength(data.worker) > 2048
            || !Number.isSafeInteger(data.sequence) || data.sequence < 0
            || typeof data.type !== "string" || !data.type.trim()
            || !Number.isFinite(data.client_time) || data.client_time < 0
            || data.details === undefined
            || typeof msg.messageId !== "string" || !msg.messageId) {
            console.error("❌ Invalid log message. Skipping.");
            continue;
        }

        // Use the Lambda region, never a client-selected destination
        const region = process.env.AWS_REGION;
        if (!region) throw new Error("AWS_REGION is not configured.");
        if (data.region !== region) {
            console.error("❌ Log region does not match the Lambda region. Skipping.");
            continue;
        }
        let seq = `${data.sequence}_${msg.messageId}`;

        data.server_time = Date.now();
        data.last_processed_time = data.server_time;
        data.details = JSON.stringify(data.details);

        // Initialize DynamoDB client
        const dynamodbClient = new DynamoDBClient({ region });

        try {
            await writeToDB(data, seq, 1, dynamodbClient);
        } catch (error) {
            console.error(`❌ Failed to write log ${msg.messageId}:`, error.name);
            batchItemFailures.push({ itemIdentifier: msg.messageId });
        }
    }

    return { batchItemFailures };
};

async function writeToDB(data, seq, tryNum, dynamodbClient) {
    // Keep the same key across retries and distinguish separate SQS messages
    data.sequence = `1_${seq}`;
    // Record the write attempt independently of the event key.
    data.write_attempt = tryNum;
    let table_name = `Crowd_Frame-${data.task}_${data.batch}_Logger`;

    try {
        const params = {
            TableName: table_name,
            Item: marshall(data),
            ConditionExpression: "attribute_not_exists(#worker) AND attribute_not_exists(#sequence)",
            ExpressionAttributeNames: { "#worker": "worker", "#sequence": "sequence" }
        };

        await dynamodbClient.send(new PutItemCommand(params));
    } catch (error) {
        if (error.name === "ConditionalCheckFailedException") {
            // Update only the last processing time; older invocations cannot move it backwards.
            try {
                await dynamodbClient.send(new UpdateItemCommand({
                    TableName: table_name,
                    Key: marshall({ worker: data.worker, sequence: data.sequence }),
                    UpdateExpression: "SET #last = :time",
                    ConditionExpression: "attribute_exists(#worker) AND attribute_exists(#sequence) AND (attribute_not_exists(#last) OR #last < :time)",
                    ExpressionAttributeNames: { "#worker": "worker", "#sequence": "sequence", "#last": "last_processed_time" },
                    ExpressionAttributeValues: marshall({ ":time": data.last_processed_time }),
                    ReturnValues: "NONE"
                }));
            } catch (updateError) {
                if (updateError.name !== "ConditionalCheckFailedException") throw updateError;
            }
            return;
        }
        console.error(`❌ DynamoDB Error (Attempt ${tryNum}):`, error.name);

        // Retry on transient errors
        if (tryNum < 3 && error.name === "ProvisionedThroughputExceededException") {
            console.warn(`🔁 Retrying (Attempt ${tryNum + 1})...`);
            await writeToDB(data, seq, tryNum + 1, dynamodbClient);
        } else {
            console.error("⛔ Log write failed.");
            throw error;
        }
    }
}
