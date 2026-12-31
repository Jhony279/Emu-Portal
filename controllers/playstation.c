
/* --- Emu-Portal ---------------------------------------------------------------------------
   Goes between the PlayStation core's own source and controllers.c, which calls this a few
   times a second with what is wanted in ports 2, 3 and 4.

   The console has two ports. The third and fourth player need a multitap, which would confuse
   the many games that do not know it, so it is only there while one of them is.

   The portal writes the number of the disc to put in, counted from 1, to $EMU_PORTAL_CTL/disc. */

#include <stdio.h>
#include <stdlib.h>

/* The core puts its own file functions in place of these. */
#undef FILE
#undef fopen
#undef fclose
#undef fscanf
#undef fprintf

static void emu_portal_playstation(const unsigned *ports)
{
   static unsigned disc = 1, closing;
   const char *folder = getenv("EMU_PORTAL_CTL");
   int multitap = ports[1] || ports[2];
   unsigned wanted = 0;
   char path[512];
   FILE *file;

   if (multitap != multitap1)
   {
      multitap1 = multitap;
      padChanged();
   }

   if (closing && --closing == 0)
   {
      disk_set_eject_state(false);
      fprintf(stderr, "[emu-portal] disc %u is in\n", disc);
   }
   if (closing || !folder || !*folder)
      return;
   snprintf(path, sizeof(path), "%s/disc", folder);
   file = fopen(path, "r");
   if (!file)
      return;
   if (fscanf(file, "%u", &wanted) != 1)
      wanted = 0;
   fclose(file);
   if (wanted == disc || wanted < 1 || wanted > disk_count)
      return;
   disc = wanted;
   disk_set_eject_state(true);
   disk_set_image_index(disc - 1);
   closing = 6; /* about a second and a half, in which games notice the open lid */
}
#define EMU_PORTAL_PLUG emu_portal_playstation
