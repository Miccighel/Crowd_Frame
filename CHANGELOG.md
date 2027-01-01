# Changelog

<a name="release-3-1-0"></a>

## 3.1.0 (2027-01-01)

- Show the Prolific link, copy buttons for submission tokens or the next attempt above any task messages. Keep the optional comment open and the completion instructions visible if the comment fails to save.
- When reopening a completed assignment without a personal link, require a matching participant ID to show the tokens or accept a comment. Protect existing responses from being overwritten by a comment.
- Use `worker_document_fields` in `task.json` or select document fields in the Generator to limit what the worker API returns. The document CSV keeps all fields from `hits.json`. Batches without a field list keep their current behavior. Review the fields used by your [gold checks](README.md#gold-checks) before enabling this option.
- Preserve list values in saved documents even when the first document has an empty list.
- Include access records without a HIT in `workers_acl.csv`. These rows have an empty `unit_id` and do not count as assignments. The export includes the ACL table name and parsed dates even when the worker has no saved snapshot.
- Export each document position in each HIT from `hits.json`. In `workers_documents.csv`, use `task_name`, `batch_name`, `unit_id` and `document_index` to match answers. The `unit_ids` and `worker_ids` lists have been removed.
- Allow shared administrators with permission for the batch to delete individual ACL assignments and Data records. Run `init.py` again for an existing shared batch to grant the permission to its administrator and publish the updated dashboard.
- Try the optional pointwise task in the [Quickstart](README.md#quickstart). Each of the [11 examples](README.md#examples) now contains one or two HITs. The magnitude estimation example includes a practice round and a custom gold check.
- **Before upgrading.** For an existing AWS installation, update the WorkerResume Lambda and its execution policy before running `init.py` with 3.1.0 for a batch that uses personal links. The new execution policy allows the worker API to check whether the batch accepts new assignments.
- Previously deployed batches retain their Cognito pools and IAM roles. With the dedicated administrator setup, the dashboard also supports deleting ACL or Data records, scanning the whole Data table, deleting private files and applying HIT token fixes. The existing `?admin=true` entry remains available for deployments that have not been republished.
- `init.py` keeps existing AWS Budget actions. For dedicated worker roles, it can create an action that applies `AWSDenyAll` to that role, `config-user` and `mturk-user` when actual costs reach 95% of the budget. It creates no IAM budget action for a shared worker role.
- Add **Require full video playback** for pointwise tasks. When enabled, workers must play each supported video in full before continuing. Once the app records the completed playback, workers can resume the same attempt without watching the video again. [Video Playback](README.md#video-playback)
- Display video files at their original size when space allows. Give the timestamp slider an accessible label and let it seek in a document with one native video.
- Bring the next step into view after navigation.
- Resume the open visit after a reload so time spent on another document is excluded from a return visit. Keep the existing CSV columns for time and access counts.
- New batches with personal links reuse a guest pool and worker IAM role per AWS region and private bucket. Workers receive their task configuration and assigned HIT through the batch API. Existing batches retain their current access.
- For batches using the worker resume API, return only the assigned HIT and provide its output token through a separate request after successful completion. The generated worker role blocks direct access to `hits.json`, and production builds exclude the local copy of that file.
- For Prolific batches with personal links, keep the completion code in the private batch registry and return it after checking the saved completion records and the quality results reported by the frontend. Show **Continue to Prolific** again when the worker reopens the completed attempt. If a worker finishes successfully before the deadline, the same tab has one extra minute to retrieve the completion code.
- New batches share a Cognito user pool and Generator API. Administrators can copy configurations from batches they can read into batches they can edit. Access to worker records requires a separate permission. Existing batches retain their current admin access.
- Shared administrators can inspect private files and HIT token mismatches without changing them.
- Administrators can pause and resume new assignments for their batch from `/admin`. Workers with an existing assignment can continue. Recruitment on the crowdsourcing platform is managed separately.

<a name="release-3-0-0"></a>

## 3.0.0 (2026-12-23)

- **Before upgrading.** The CSV columns produced by `download.py` have changed. Review the joins and column names in your analysis scripts. `workers_documents.csv` now has one row per document ID and batch, and `workers_answers.csv` includes the batch and attempt for each saved response.
- `paid` records successful completion of the assignment in Crowd_Frame. In `workers_answers.csv`, `global_outcome` records the result of each attempt. Check platform reports for submission approval. [Task results](README.md#task-results)
- The administrator dashboard uses a Cognito account for the task and batch. The setup AWS profile needs permission to provision Cognito and manage IAM roles and policies. [Administrator authentication](README.md#administrator-authentication)
- Workers in new stepper batches can use a personal link to resume the same attempt in another browser or on another device. They keep their assignment, saved answers, recorded times and original deadline. Existing batches without personal links and conversational batches continue to use the earlier worker flow. [Worker access](README.md#worker-access)
- Restore saved answers and countdown positions when a worker returns to a task.
- Improve navigation, questionnaires, chat, source search and video assessments.
- Show saving progress during step navigation.
- Give workers temporary AWS credentials through a Cognito guest pool and IAM role dedicated to their task and batch.
- Restrict AWS permissions for worker data and block direct worker writes to the logger tables.
- Refresh cached assets when publishing updates and improve configuration reloads in the generator.
- Support local development with manual configurations and update the HIT solver image. Run the solver from the generator or from the terminal. [HIT allocation](README.md#solver-from-the-terminal)
- Improve exports for document answers, questionnaires, recorded times and access counts.
- Refresh only the selected batches and handle paginated results. Keep worker snapshot filenames stable and preserve the original worker IDs in the data.
- Update to Python 3.13, Angular 22, Node 24.24.0 and Yarn 4.19.0 with Plug’n’Play.
- Update `domutils` to 4.1.2 and `parse5` to 8.1.1.
- Revise the setup guide and improve English and Italian labels.
