
/* --- Emu-Portal ---------------------------------------------------------------------------
   Added to the end of the SNES, N64 and PlayStation cores' libretro source, see the Dockerfile,
   which also renames their own retro_run. Controllers are plugged in while the game runs, when
   friends join. The portal writes what is in ports 2, 3 and 4 as libretro device numbers (0 is nothing)
   to $EMU_PORTAL_CTL/controllers, and then a number that resets the console when it changes. */

#include <stdio.h>
#include <stdlib.h>

/* Some cores put their own file functions in place of these. */
#undef FILE
#undef fopen
#undef fclose
#undef fscanf
#undef fprintf

void retro_run(void)
{
   static char path[512];
   static unsigned frame, now[4];
   static int known;

   if (frame == 0)
   {
      const char *folder = getenv("EMU_PORTAL_CTL");
      if (folder && *folder)
         snprintf(path, sizeof(path), "%s/controllers", folder);
   }
   if (path[0] && frame % 15 == 0)
   {
      unsigned want[4];
      int count = 0;
      FILE *file = fopen(path, "r");
      if (file)
      {
         count = fscanf(file, "%u %u %u %u", &want[0], &want[1], &want[2], &want[3]);
         fclose(file);
      }
      if (count == 4)
      {
         unsigned port;
#ifdef EMU_PORTAL_PLUG
         EMU_PORTAL_PLUG(want);
#endif
         for (port = 0; port < 3; port++)
            if (!known || want[port] != now[port])
            {
               retro_set_controller_port_device(port + 1, want[port]);
               fprintf(stderr, "[emu-portal] port %u: device %u\n", port + 2, want[port]);
            }
         if (known && want[3] != now[3])
         {
            fprintf(stderr, "[emu-portal] reset\n");
            retro_reset();
         }
         for (port = 0; port < 4; port++)
            now[port] = want[port];
         known = 1;
      }
   }
   frame++;
   emu_portal_core_run();
}
