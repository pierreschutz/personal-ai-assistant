# Recurring Issues

Linear recurring issues are implemented as templates of type `"recurringIssue"`. Each template generates a new issue automatically after the due date passes.

**Create them in the Linear app:** the settings page below → `+`, or an issue's `…` → Convert into → Recurring issue. Don't
create them through the API: it accepts a schedule (`templateCreate`) that then never makes a ticket.

Set an assignee and the required labels (`labels.md`) in the template. Linear makes each ticket on its own servers, so the
Linear hook never sees it.

### List / inspect recurring issues

```graphql
{ teams { nodes { templates { nodes { id name type templateData } } } } }
```

Filter by `type == "recurringIssue"` in results.

### Delete a recurring issue

```graphql
mutation { templateDelete(id: "<template-id>") { success } }
```

### Settings page

In the Linear app: Settings → Teams → the team → Recurring issues.
