/**
 * BigManai Omarchy Panel Plugin
 *
 * This plugin displays a consolidated status overview of the BigManai website
 * and related services (Uptime, Server Health, Weather, GitHub Status)
 * in an Omarchy Panel overlay.
 *
 * --- INSTRUCTIONS ---
 * 1. SAVE THIS FILE AS BigManaiPlugin.ts
 * 2. REPLACE ALL PLACEHOLDERS (e.g., YOUR_ENDPOINT_HERE, YOUR_API_KEY) with your actual service URLs and keys.
 * 3. Load this plugin into your Omarchy configuration.
 * ---------------------
 */

// --- CONFIGURATION ---
// REPLACE THESE PLACEHOLDERS WITH YOUR ACTUAL ENDPOINTS AND KEYS
const CONFIG = {
    // 1. BigManai Status/Health Endpoint
    STATUS_ENDPOINT: "YOUR_ENDPOINT_HERE/status", // E.g., https://bigmanai.com/api/health
    STATUS_API_KEY: "YOUR_BIGMANAI_KEY",

    // 2. Weather Service Endpoint
    WEATHER_ENDPOINT: "YOUR_WEATHER_SERVICE_URL", // E.g., OpenWeatherMap API
    WEATHER_API_KEY: "YOUR_WEATHER_KEY",

    // 3. GitHub Status Checker
    GITHUB_CHECKER_ENDPOINT: "https://api.github.com/repos/bigmanai/repo-name/state", // Replace with actual repo
    
    // 4. Log Viewer (Note: Full log streaming is complex and requires WebSockets or polling. This placeholder shows polling/fetching a summary.)
    LOG_ENDPOINT: "YOUR_SERVER_LOGS_SUMMARY_URL", // E.g., https://bigmanai.com/api/logs/summary
};

/**
 * Fetches and processes the server uptime and health status.
 * @returns {Promise<{status: string, message: string}>}
 */
async function fetchServerStatus() {
    try {
        const response = await fetch(CONFIG.STATUS_ENDPOINT, {
            method: 'GET',
            headers: {
                'Authorization': \`Bearer \${CONFIG.STATUS_API_KEY}\`,
                'Content-Type': 'application/json'
            }
        });
        if (!response.ok) {
            return { status: '🔴 DOWN', message: \`HTTP Error: \${response.status}\` };
        }
        const data = await response.json();
        // ASSUMING the endpoint returns an object with a 'health' property
        const healthStatus = data.health?.status || 'UNKNOWN'; 
        const uptime = data.metrics?.uptime || 'N/A';
        return { 
            status: healthStatus === 'OK' ? '🟢 UP' : '🟡 WARNING', 
            message: \`Health: \${healthStatus}. Uptime: \${uptime}\` 
        };
    } catch (error) {
        console.error("Status fetch error:", error);
        return { status: '🔴 ERROR', message: 'Could not reach server.' };
    }
}

/**
 * Fetches the current weather data.
 * @returns {Promise<{status: string, message: string}>}
 */
async function fetchWeather() {
    try {
        // Weather data often requires location parameters
        const response = await fetch(CONFIG.WEATHER_ENDPOINT, {
            method: 'GET',
            headers: {
                'Accept': 'application/json',
                'API-Key': CONFIG.WEATHER_API_KEY
            },
            // Add location parameters if required by your API
        });
        if (!response.ok) {
            return { status: '🔴 DOWN', message: 'Weather service unavailable.' };
        }
        const data = await response.json();
        // ASSUMING the endpoint returns data like { temp: 25, condition: 'Sunny' }
        const temp = data.main?.temp || 'N/A';
        const condition = data.weather?.[0]?.description || 'Unknown';
        return { 
            status: '☀️ OK', 
            message: \`Weather: \${condition}, \${temp}°C\` 
        };
    } catch (error) {
        console.error("Weather fetch error:", error);
        return { status: '🔴 ERROR', message: 'Weather service offline.' };
    }
}

/**
 * Checks the status of the GitHub repository.
 * @returns {Promise<{status: string, message: string}>}
 */
async function checkGithubStatus() {
    try {
        const response = await fetch(CONFIG.GITHUB_CHECKER_ENDPOINT, {
            method: 'GET',
            headers: { 'Accept': 'application/vnd.github.v3+json' }
        });
        if (response.status === 404) {
            return { status: '⚫ N/A', message: 'Repository not found.' };
        }
        if (!response.ok) {
             return { status: '🔴 DOWN', message: \`GitHub API Error: \${response.status}\` };
        }
        // ASSUMING the endpoint returns { state: "active" | "maintenance" | "archived" }
        const data = await response.json();
        const state = data.state || 'unknown';
        let statusIcon = '⚫';
        if (state === 'active') {
            statusIcon = '🟢';
        } else if (state === 'maintenance') {
            statusIcon = '🟠';
        }
        return { status: statusIcon, message: \`GitHub Status: \${state}\` };

    } catch (error) {
        console.error("GitHub fetch error:", error);
        return { status: '🔴 ERROR', message: 'Could not reach GitHub.' };
    }
}

/**
 * Fetches a summary of recent logs.
 * @returns {Promise<{status: string, message: string}>}
 */
async function fetchLogSummary() {
    try {
        const response = await fetch(CONFIG.LOG_ENDPOINT, {
            method: 'GET',
            headers: {
                'Authorization': \`Bearer \${CONFIG.STATUS_API_KEY}\`
            }
        });
        if (!response.ok) {
            return { status: '🔴 DOWN', message: 'Log service unavailable.' };
        }
        const data = await response.json();
        // ASSUMING the endpoint returns a summary like { errors: 3, warnings: 5, lastEntry: '2026-12-24 10:00:00' }
        const errors = data.errors || 0;
        const lastEntry = data.lastEntry || 'N/A';
        
        if (errors > 0) {
            return { status: '🟡 WARNING', message: \`\${errors} recent errors. Last: \${lastEntry}\` };
        } else {
            return { status: '🟢 OK', message: 'Logs clear. Last: ' + lastEntry };
        }
    } catch (error) {
        console.error("Log fetch error:", error);
        return { status: '🔴 ERROR', message: 'Log service offline.' };
    }
}


/**
 * The main function that orchestrates all checks and renders the panel content.
 * This function must conform to the Omarchy Panel interface.
 */
export default async function() {
    // Run all monitoring tasks in parallel for speed
    const [status, weather, github, logs] = await Promise.all([
        fetchServerStatus(),
        fetchWeather(),
        checkGithubStatus(),
        fetchLogSummary()
    ]);

    // Build the Panel content structure
    const contentHTML = \`
        <div style="font-family: sans-serif; padding: 10px; color: #E0E0E0; background: rgba(30, 30, 30, 0.85); border-radius: 8px;">
            <h3 style="margin-top: 0; color: #4CAF50; border-bottom: 1px solid #444; padding-bottom: 5px;">BigManai Status Dashboard</h3>
            
            <div style="margin-bottom: 15px; padding: 8px; border: 1px solid #333; border-radius: 4px; background: #222;">
                <p style="margin: 0; font-weight: bold;">Server Health:</p>
                <p style="margin: 0; color: \${status.status.startsWith('🟢') ? '#4CAF50' : status.status.startsWith('🔴') ? '#F44336' : '#FFEB3B'}; font-size: 1.1em;">\${status.status} - \${status.message}</p>
            </div>

            <div style="display: flex; justify-content: space-between; margin-bottom: 15px;">
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">Weather</p>
                    <p style="margin: 0; font-size: 1em;">\${weather.status} - \${weather.message}</p>
                </div>
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">GitHub</p>
                    <p style="margin: 0; font-size: 1em;">\${github.status} - \${github.message}</p>
                </div>
            </div>

            <div style="display: flex; justify-content: space-between;">
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">Logs Summary</p>
                    <p style="margin: 0; font-size: 1em;">\${logs.status} - \${logs.message}</p>
                </div>
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">(Placeholder for detailed logs/widgets)</p>
                    <p style="margin: 0; font-size: 0.8em; color: #777;">Detailed logs require custom API integration.</p>
                </div>
            </div>
        </div>
    \`;

    // Return the HTML content for the Omarchy Panel to render
    return \`
        {
            "type": "panel",
            "title": "BigManai Monitor",
            "content": \${contentHTML}
        }
    \`;
}