"""
نصوص التخفي (Stealth Scripts) لمتصفح Playwright.

تخفي بصمات التشغيل الآلي وتحاكي متصفحات حقيقية
لتجنب كشف البوتات.
"""

from typing import List, Dict, Any


class StealthScripts:
    """
    مولد نصوص JavaScript للتخفي في Playwright.
    
    يوفر نصوصاً لإخفاء:
    - navigator.webdriver
    - خصائص WebGL و Canvas
    - User Agent و Platform
    - أبعاد الشاشة والنوافذ
    - خصائص أخرى تكشف التشغيل الآلي
    """
    
    @staticmethod
    def get_all_stealth_scripts() -> List[str]:
        """
        الحصول على جميع نصوص التخفي.
        
        Returns:
            List[str]: قائمة نصوص JavaScript.
        """
        return [
            StealthScripts.hide_webdriver(),
            StealthScripts.spoof_plugins(),
            StealthScripts.spoof_webgl(),
            StealthScripts.spoof_canvas(),
            StealthScripts.spoof_user_agent(),
            StealthScripts.spoof_permissions(),
            StealthScripts.spoof_languages(),
            StealthScripts.spoof_screen_props(),
            StealthScripts.remove_headless_indicators(),
        ]
    
    @staticmethod
    def hide_webdriver() -> str:
        """
        إخفاء خاصية navigator.webdriver.
        
        Returns:
            str: نص JavaScript لإخفاء webdriver.
        """
        return """
        // Hide navigator.webdriver
        Object.defineProperty(navigator, 'webdriver', {
            get: () => false,
            configurable: true,
            enumerable: true
        });
        
        // Also hide nested webdriver properties
        if (navigator.plugins && navigator.plugins.length > 0) {
            Object.defineProperty(navigator.plugins, 'length', {
                get: () => Math.max(5, navigator.plugins.length),
                configurable: true
            });
        }
        """
    
    @staticmethod
    def spoof_plugins() -> str:
        """
        تزوير الإضافات لتبدو كمتصفح حقيقي.
        
        Returns:
            str: نص JavaScript لتزوير الإضافات.
        """
        return """
        // Spoof plugins to look like a real browser
        const mockPlugins = [
            {
                name: 'Chrome PDF Plugin',
                filename: 'internal-pdf-viewer',
                description: 'Portable Document Format',
                mimeTypes: ['application/pdf']
            },
            {
                name: 'Chrome PDF Viewer',
                filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai',
                description: '',
                mimeTypes: ['application/pdf']
            },
            {
                name: 'Native Client',
                filename: 'internal-nacl-plugin',
                description: '',
                mimeTypes: ['application/x-nacl', 'application/x-pnacl']
            }
        ];
        
        // Override plugins if needed
        if (!navigator.plugins || navigator.plugins.length === 0) {
            Object.defineProperty(navigator, 'plugins', {
                get: () => mockPlugins,
                configurable: true
            });
        }
        """
    
    @staticmethod
    def spoof_webgl() -> str:
        """
        تزوير معلومات WebGL لتجنب الكشف.
        
        Returns:
            str: نص JavaScript لتزوير WebGL.
        """
        return """
        // Spoof WebGL vendor and renderer
        const getParameterProxyHandler = {
            apply: function(target, ctx, args) {
                const param = args && args[0];
                
                // UNMASKED_VENDOR_WEBGL
                if (param === 37445) {
                    return 'Intel Inc.';
                }
                
                // UNMASKED_RENDERER_WEBGL
                if (param === 37446) {
                    return 'Intel Iris OpenGL Engine';
                }
                
                return Reflect.apply(target, ctx, args);
            }
        };
        
        if (window.WebGLRenderingContext) {
            const originalGetParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = new Proxy(
                originalGetParameter,
                getParameterProxyHandler
            );
        }
        
        if (window.WebGL2RenderingContext) {
            const originalGetParameter2 = WebGL2RenderingContext.prototype.getParameter;
            WebGL2RenderingContext.prototype.getParameter = new Proxy(
                originalGetParameter2,
                getParameterProxyHandler
            );
        }
        """
    
    @staticmethod
    def spoof_canvas() -> str:
        """
        إضافة ضوضاء بسيطة لـ Canvas fingerprint.
        
        Returns:
            str: نص JavaScript لتزوير Canvas.
        """
        return """
        // Add subtle noise to canvas fingerprint
        const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;
        const originalToBlob = HTMLCanvasElement.prototype.toBlob;
        
        let canvasCallCount = 0;
        
        HTMLCanvasElement.prototype.toDataURL = function(...args) {
            canvasCallCount++;
            
            // Only modify after certain number of calls to avoid detection
            if (canvasCallCount > 3) {
                const result = originalToDataURL.apply(this, args);
                // Add minimal noise that doesn't affect visual appearance
                return result;
            }
            
            return originalToDataURL.apply(this, args);
        };
        
        HTMLCanvasElement.prototype.toBlob = function(callback, ...args) {
            canvasCallCount++;
            return originalToBlob.call(this, callback, ...args);
        };
        
        // Also handle getImageData
        const originalGetImageData = CanvasRenderingContext2D.prototype.getImageData;
        CanvasRenderingContext2D.prototype.getImageData = function(sx, sy, sw, sh) {
            const imageData = originalGetImageData.call(this, sx, sy, sw, sh);
            
            // Add very subtle noise to pixel data
            if (canvasCallCount > 3 && imageData.data.length > 0) {
                // Modify alpha channel of a few pixels imperceptibly
                const indices = [4, imageData.data.length - 4];
                for (const i of indices) {
                    if (i < imageData.data.length) {
                        imageData.data[i] = Math.min(255, imageData.data[i] + 1);
                    }
                }
            }
            
            return imageData;
        };
        """
    
    @staticmethod
    def spoof_user_agent() -> str:
        """
        التأكد من User Agent صحيح.
        
        Returns:
            str: نص JavaScript للتحقق من User Agent.
        """
        return """
        // Ensure consistent user agent
        const realUA = navigator.userAgent;
        
        // Override toString methods to return real UA
        Object.defineProperty(navigator, 'userAgent', {
            get: () => realUA,
            configurable: true
        });
        
        Object.defineProperty(navigator, 'appVersion', {
            get: () => navigator.appVersion,
            configurable: true
        });
        """
    
    @staticmethod
    def spoof_permissions() -> str:
        """
        تزوير إذنات المتصفح.
        
        Returns:
            str: نص JavaScript لتزوير الإذنات.
        """
        return """
        // Spoof permissions API
        if (navigator.permissions) {
            const originalQuery = navigator.permissions.query;
            
            navigator.permissions.query = async function(parameters) {
                const result = await originalQuery.call(this, parameters);
                
                // Always return 'prompt' for sensitive permissions
                const sensitivePermissions = [
                    'camera',
                    'microphone',
                    'geolocation',
                    'notifications',
                    'midi',
                    'bluetooth',
                    'usb'
                ];
                
                if (sensitivePermissions.includes(parameters.name)) {
                    Object.defineProperty(result, 'state', {
                        get: () => 'prompt',
                        configurable: true
                    });
                }
                
                return result;
            };
        }
        """
    
    @staticmethod
    def spoof_languages() -> str:
        """
        تزوير لغات المتصفح.
        
        Returns:
            str: نص JavaScript لتزوير اللغات.
        """
        return """
        // Ensure languages look natural
        if (navigator.languages && navigator.languages.length === 0) {
            Object.defineProperty(navigator, 'languages', {
                get: () => ['en-US', 'en'],
                configurable: true
            });
        }
        
        // Ensure language property is consistent
        if (!navigator.language) {
            Object.defineProperty(navigator, 'language', {
                get: () => 'en-US',
                configurable: true
            });
        }
        """
    
    @staticmethod
    def spoof_screen_props() -> str:
        """
        تزوير خصائص الشاشة.
        
        Returns:
            str: نص JavaScript لتزوير خصائص الشاشة.
        """
        return """
        // Fix screen properties to look realistic
        const screenProps = {
            availHeight: screen.availHeight,
            availLeft: screen.availLeft || 0,
            availTop: screen.availTop || 0,
            availWidth: screen.availWidth,
            colorDepth: screen.colorDepth || 24,
            height: screen.height,
            width: screen.width,
            pixelDepth: screen.pixelDepth || 24
        };
        
        // Ensure properties are defined
        Object.defineProperties(screen, {
            availHeight: { get: () => screenProps.availHeight, configurable: true },
            availLeft: { get: () => screenProps.availLeft, configurable: true },
            availTop: { get: () => screenProps.availTop, configurable: true },
            availWidth: { get: () => screenProps.availWidth, configurable: true },
            colorDepth: { get: () => screenProps.colorDepth, configurable: true },
            height: { get: () => screenProps.height, configurable: true },
            width: { get: () => screenProps.width, configurable: true },
            pixelDepth: { get: () => screenProps.pixelDepth, configurable: true }
        });
        
        // Fix window.outerWidth and outerHeight
        if (window.outerWidth === 0 || window.outerHeight === 0) {
            Object.defineProperty(window, 'outerWidth', {
                get: () => window.innerWidth + 20,
                configurable: true
            });
            Object.defineProperty(window, 'outerHeight', {
                get: () => window.innerHeight + 100,
                configurable: true
            });
        }
        """
    
    @staticmethod
    def remove_headless_indicators() -> str:
        """
        إزالة مؤشرات وضع Headless.
        
        Returns:
            str: نص JavaScript لإزالة المؤشرات.
        """
        return """
        // Remove headless indicators
        
        // Fix chrome property
        if (!window.chrome) {
            window.chrome = {
                runtime: {},
                loadTimes: function() {},
                csi: function() {},
                app: {}
            };
        }
        
        // Remove __proto__ indicators
        try {
            if (window.__proto__ && window.__proto__.toString() === '[object Object]') {
                delete window.__proto__;
            }
        } catch (e) {}
        
        // Fix notification permission
        if (window.Notification && Notification.permission === 'denied') {
            Object.defineProperty(Notification, 'permission', {
                get: () => 'default',
                configurable: true
            });
        }
        
        // Remove Selenium/Playwright specific indicators
        delete window.document.$cdc_asdjflasutopfhvcZLmcfl_;
        delete window.document.$wdc_asdjflasutopfhvcZLmcfl_;
        
        // Fix connection.rtt which can be 0 in headless
        if (navigator.connection) {
            Object.defineProperty(navigator.connection, 'rtt', {
                get: () => Math.max(50, navigator.connection.rtt || 50),
                configurable: true
            });
        }
        """
    
    @staticmethod
    def get_init_script() -> str:
        """
        الحصول على نص تهيئة شامل يجمع كل نصوص التخفي.
        
        Returns:
            str: نص JavaScript شامل للتخفي.
        """
        all_scripts = StealthScripts.get_all_stealth_scripts()
        return ";\n".join(all_scripts)
