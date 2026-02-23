import logging
from datetime import datetime
from flask import Blueprint, request, jsonify
from src.models.detector import PhishingDetector
from src.utils.feature_extractor import FeatureExtractor
from src.utils.email_parser import EmailParser

logger = logging.getLogger(__name__)

# Create blueprint
api_bp = Blueprint('api', __name__, url_prefix='/api/v1')

# Initialize components
detector = None
feature_extractor = FeatureExtractor()
email_parser = EmailParser()

def init_api(app, phishing_detector: PhishingDetector):
    """Initialize API with detector instance"""
    global detector
    detector = phishing_detector
    app.register_blueprint(api_bp)

@api_bp.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.utcnow().isoformat(),
        'model_loaded': detector is not None and detector.model is not None
    }), 200

@api_bp.route('/scan/email', methods=['POST'])
def scan_email():
    """Scan email for phishing"""
    try:
        data = request.get_json()
        
        if not data or 'email_content' not in data:
            return jsonify({'error': 'Missing email_content'}), 400
        
        email_content = data['email_content']
        
        # Parse email
        parsed = email_parser.parse_email(email_content)
        
        # Extract features
        features = feature_extractor.extract_email_features(email_content)
        
        # Ensure all values are numeric and proper type
        try:
            feature_vector = [
                float(features.get('subject_length', 0)),
                float(features.get('body_length', 0)),
                float(features.get('url_count', 0)),
                float(features.get('urgent_words', 0)),
                float(features.get('financial_words', 0)),
                float(features.get('personal_words', 0)),
                float(features.get('action_words', 0)),
                float(features.get('urgency_score', 0)),
                float(features.get('url_risk_score', 0)),
                float(features.get('suspicious_urls', 0)),
                float(features.get('sender_domain_mismatch', 0)),
                float(features.get('sender_suspicious', 0)),
                float(features.get('excessive_links', 0)),
                float(features.get('short_body', 0)),
                float(features.get('many_exclamations', 0)),
                float(features.get('unusual_capitals', 0)),
            ]
        except (ValueError, TypeError) as e:
            logger.error(f"Error converting features to float: {e}")
            feature_vector = [0.0] * 16
        
        import numpy as np
        feature_vector = np.array(feature_vector, dtype=np.float32)
        
        # Make prediction
        prediction, confidence = detector.predict(
            features.get('full_text', ''),
            feature_vector
        )
        
        is_phishing = prediction == 1
        
        return jsonify({
            'is_phishing': is_phishing,
            'confidence': float(confidence),
            'risk_level': _get_risk_level(is_phishing, confidence),
            'details': {
                'subject': parsed.get('subject', ''),
                'sender': parsed.get('sender', ''),
                'url_count': features.get('url_count', 0),
                'suspicious_urls': features.get('suspicious_urls', 0),
                'urls': parsed.get('urls', [])
            },
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        logger.error(f"Error scanning email: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@api_bp.route('/scan/url', methods=['POST'])
def scan_url():
    """Scan URL for phishing"""
    try:
        data = request.get_json()
        
        if not data or 'url' not in data:
            return jsonify({'error': 'Missing url'}), 400
        
        url = data['url'].strip()
        
        # Validate URL format
        if not url.startswith(('http://', 'https://')):
            url = 'http://' + url
        
        # Extract URL features
        features = feature_extractor.extract_url_features(url)
        
        # Create feature vector for model prediction (16 features to match email)
        feature_vector = [
            features['url_length'],           
            len(url),                          
            int(features['has_ip']),           
            int(features['has_suspicious_pattern']),
            int(not features['uses_https']),  
            int(features['has_port']),        
            int(features['suspicious_tld']),  
            0,  
            float(features.get('risk_score', 0.0)),
            int(features['has_suspicious_pattern']),
            0,  
            0,  
            0,  
            0,  
            0,  
            0   
        ]
        
        import numpy as np
        feature_vector = np.array(feature_vector, dtype=np.float32)
        
        # Perform initial URL validation (quick check)
        is_suspicious_url = _quick_url_check(url)
        
        # Make prediction (using URL as text)
        prediction, confidence = detector.predict(url, feature_vector)
        
        # If quick check found issues, boost confidence
        if is_suspicious_url and prediction == 0 and confidence < 0.6:
            prediction = 1
            confidence = 0.7
        
        is_phishing = prediction == 1
        
        return jsonify({
            'url': url,
            'is_phishing': is_phishing,
            'confidence': float(confidence),
            'risk_level': _get_risk_level(is_phishing, confidence),
            'details': {
                'domain': features['domain'],
                'has_ip': features['has_ip'],
                'uses_https': features['uses_https'],
                'url_length': features['url_length'],
                'suspicious_pattern': features['has_suspicious_pattern'],
                'suspicious_tld': features['suspicious_tld']
            },
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        logger.error(f"Error scanning URL: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500
        return jsonify({'error': str(e)}), 500

@api_bp.route('/scan/batch', methods=['POST'])
def scan_batch():
    """Scan multiple emails/URLs in batch"""
    try:
        data = request.get_json()
        
        if not data or 'items' not in data:
            return jsonify({'error': 'Missing items'}), 400
        
        items = data['items']
        results = []
        
        for item in items:
            try:
                if 'email_content' in item:
                    # Scan as email
                    parsed = email_parser.parse_email(item['email_content'])
                    features = feature_extractor.extract_email_features(item['email_content'])
                    
                    feature_vector = [
                        features['subject_length'],
                        features['body_length'],
                        features['url_count'],
                        features['urgent_words'],
                        features['financial_words'],
                        features['personal_words'],
                        features['action_words'],
                        features['urgency_score'],
                        float(features['url_risk_score']),
                        features['suspicious_urls'],
                        int(features['sender_domain_mismatch']),
                        int(features['sender_suspicious']),
                        int(features['excessive_links']),
                        int(features['short_body']),
                        int(features['many_exclamations']),
                        int(features['unusual_capitals']),
                    ]
                    
                    import numpy as np
                    feature_vector = np.array(feature_vector)
                    
                    prediction, confidence = detector.predict(
                        features['full_text'],
                        feature_vector
                    )
                    
                    results.append({
                        'type': 'email',
                        'is_phishing': prediction == 1,
                        'confidence': float(confidence),
                        'risk_level': _get_risk_level(prediction == 1, confidence)
                    })
                    
                elif 'url' in item:
                    # Scan as URL
                    features = feature_extractor.extract_url_features(item['url'])
                    
                    feature_vector = [
                        features['url_length'],
                        features['subdomain_count'],
                        int(features['has_ip']),
                        int(features['has_suspicious_pattern']),
                        int(not features['uses_https']),
                        int(features['has_port']),
                        int(features['suspicious_tld']),
                        0, 0, 0, 0, 0, 0, 0, 0, 0
                    ]
                    
                    import numpy as np
                    feature_vector = np.array(feature_vector)
                    
                    prediction, confidence = detector.predict(item['url'], feature_vector)
                    
                    results.append({
                        'type': 'url',
                        'url': item['url'],
                        'is_phishing': prediction == 1,
                        'confidence': float(confidence),
                        'risk_level': _get_risk_level(prediction == 1, confidence)
                    })
            except Exception as e:
                logger.warning(f"Error processing item: {e}")
                results.append({'error': str(e)})
        
        return jsonify({
            'total': len(items),
            'results': results,
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        logger.error(f"Error in batch scan: {e}")
        return jsonify({'error': str(e)}), 500

@api_bp.route('/model/info', methods=['GET'])
def model_info():
    """Get model information"""
    try:
        return jsonify({
            'model_loaded': detector is not None and detector.model is not None,
            'vectorizer_loaded': detector is not None and detector.vectorizer is not None,
            'timestamp': datetime.utcnow().isoformat()
        }), 200
    except Exception as e:
        logger.error(f"Error getting model info: {e}")
        return jsonify({'error': str(e)}), 500

def _get_risk_level(is_phishing: bool, confidence: float) -> str:
    """Determine risk level based on phishing status and confidence"""
    if is_phishing:
        if confidence >= 0.8:
            return 'critical'
        elif confidence >= 0.6:
            return 'high'
        elif confidence >= 0.4:
            return 'medium'
        else:
            return 'low'
    else:
        # For legitimate emails/URLs, higher confidence = safer
        if confidence >= 0.8:
            return 'low'
        elif confidence >= 0.6:
            return 'low'
        elif confidence >= 0.4:
            return 'medium'
        else:
            return 'medium'  # Uncertain

def _quick_url_check(url: str) -> bool:
    """Quick heuristic check for suspicious URL patterns"""
    import re
    url_lower = url.lower()
    
    # Check for IP address
    if re.search(r'\b(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b', url):
        return True
    
    # Check for suspicious patterns
    suspicious_patterns = ['verify', 'confirm', 'update', 'login', 'signin', 'secure']
    if any(pattern in url_lower for pattern in suspicious_patterns):
        return True
    
    # Check for suspicious TLDs
    suspicious_tlds = ['.tk', '.ml', '.ga', '.cf', '.top', '.pw', '.xyz']
    if any(tld in url_lower for tld in suspicious_tlds):
        return True
    
    # Check for extremely long URLs
    if len(url) > 200:
        return True
    
    return False

