/** In place of the board while no project is configured: where to configure them. */
export function NoProjects() {
  return (
    <div className="empty">
      <b>No projects yet</b>
      Add one in the menu's Projects: a project group first, then a project of it with the git URL of its repo.
    </div>
  );
}
