/* Loads the optional local bridge adapter into every served page.
   The adapter is inert until a bridge is reachable or configured, so the app
   keeps working fully in local/test mode. */
import '../bridge/client.js';
