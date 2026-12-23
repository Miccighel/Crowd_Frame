# Changelog

## 3.0.0 (2026-12-23)

### Before upgrading

- The CSV columns produced by `download.py` have changed. Review the joins and column names in your analysis scripts. `workers_documents.csv` now has one row per document ID and batch, and `workers_answers.csv` includes the batch and attempt for each saved response.
- `paid` records successful completion of the assignment in Crowd_Frame. In `workers_answers.csv`, `global_outcome` records the result of each attempt. Check platform reports for submission approval. [Task results](README.md#task-results)
- The administrator dashboard uses a Cognito account for the task and batch. The setup AWS profile needs permission to provision Cognito and manage IAM roles and policies. [Administrator authentication](README.md#administrator-authentication)

### Worker experience

- Workers in new stepper batches can use a personal link to resume the same attempt in another browser or on another device. They keep their assignment, saved answers, recorded times and original deadline. Existing batches without personal links and conversational batches continue to use the earlier worker flow. [Worker access](README.md#worker-access)
- Restore saved answers and countdown positions when a worker returns to a task.
- Improve navigation, questionnaires, chat, source search and video assessments.
- Show saving progress during step navigation.

### Administration and deployment

- Give workers temporary AWS credentials through a Cognito guest pool and IAM role dedicated to their task and batch.
- Restrict AWS permissions for worker data and block direct worker writes to the logger tables.
- Refresh cached assets when publishing updates and improve configuration reloads in the generator.
- Support local development with manual configurations and update the HIT solver image. Run the solver from the generator or from the terminal. [HIT allocation](README.md#solver-from-the-terminal)

### Data exports

- Improve exports for document answers, questionnaires, recorded times and access counts.
- Refresh only the selected batches and handle paginated results. Keep worker snapshot filenames stable and preserve the original worker IDs in the data.

### Dependencies and documentation

- Update to Python 3.13, Angular 22, Node 24.24.0 and Yarn 4.19.0 with Plug’n’Play.
- Update `domutils` to 4.1.2 and `parse5` to 8.1.1.
- Revise the setup guide and improve English and Italian labels.
