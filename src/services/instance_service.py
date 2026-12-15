"""EC2 instance type service"""

import logging
from botocore.exceptions import ClientError, BotoCoreError

from src.models.instance_type import InstanceType, PricingInfo
from src.services.aws_client import AWSClient
from src.services.pricing_service import PricingService
from src.exceptions import AWSRegionError, InstanceTypeError

logger = logging.getLogger("instancepedia")

# DescribeInstanceTypes pages at 100. There is no local catalog: every name
# the API returns for the region is shown, including types released later.
_PAGE_SIZE = 100


def instances_from_descriptions(records: list[dict]) -> tuple[list[InstanceType], int]:
    """Parse a DescribeInstanceTypes page.

    A single record AWS has shaped in a new way is skipped and logged.
    The rest of the page is kept, so one unfamiliar type cannot hide the catalog.
    """
    parsed: list[InstanceType] = []
    skipped = 0
    for record in records:
        name = record.get("InstanceType") or "unknown"
        try:
            parsed.append(InstanceType.from_aws_response(record))
        except Exception:
            skipped += 1
            logger.warning(
                "Skipping instance type %s; DescribeInstanceTypes record could not be parsed",
                name,
                exc_info=True,
            )
    return parsed, skipped


def _take_page(response: dict, collected: list[InstanceType], seen_tokens: set[str]) -> str | None:
    """Append one page and return the next token, or None when the catalog is complete."""
    page, _skipped = instances_from_descriptions(response.get("InstanceTypes", []))
    collected.extend(page)
    token = response.get("NextToken")
    if not token or token in seen_tokens:
        return None
    seen_tokens.add(token)
    return token


async def describe_all_instance_types(ec2_client) -> list[InstanceType]:
    """Read every instance type the region currently offers.

    Follows NextToken until AWS stops sending one. Callers must not stop
    after the first page: a new type can land anywhere in the catalog.
    """
    collected: list[InstanceType] = []
    seen_tokens: set[str] = set()
    next_token: str | None = None
    while True:
        params: dict = {"MaxResults": _PAGE_SIZE}
        if next_token:
            params["NextToken"] = next_token
        response = await ec2_client.describe_instance_types(**params)
        next_token = _take_page(response, collected, seen_tokens)
        if next_token is None:
            break
    collected.sort(key=lambda item: item.instance_type)
    return collected


class InstanceService:
    """Service for fetching EC2 instance types"""

    def __init__(self, aws_client: AWSClient):
        """
        Initialize instance service
        
        Args:
            aws_client: AWS client wrapper
        """
        self.aws_client = aws_client

    def get_instance_types(self, fetch_pricing: bool = False) -> list[InstanceType]:
        """
        Fetch every instance type the region currently offers.

        The list comes from DescribeInstanceTypes, not a list checked into
        the repo, and every page is followed. A type AWS adds later shows
        up on the next run. One record that cannot be parsed is skipped.

        Args:
            fetch_pricing: If True, fetch pricing information for each instance type (slower)

        Returns:
            List of InstanceType objects

        Raises:
            Exception: If API call fails
        """
        instance_types: list[InstanceType] = []
        seen_tokens: set[str] = set()
        next_token = None
        skipped = 0

        try:
            while True:
                params: dict = {"MaxResults": _PAGE_SIZE}
                if next_token:
                    params["NextToken"] = next_token

                response = self.aws_client.ec2_client.describe_instance_types(**params)
                page, page_skipped = instances_from_descriptions(
                    response.get("InstanceTypes", [])
                )
                instance_types.extend(page)
                skipped += page_skipped

                token = response.get("NextToken")
                if not token or token in seen_tokens:
                    break
                seen_tokens.add(token)
                next_token = token

            if not instance_types and skipped:
                raise InstanceTypeError(
                    "AWS returned instance types, but none of them could be read."
                )

            instance_types = sorted(instance_types, key=lambda x: x.instance_type)
            
            # Fetch pricing if requested
            if fetch_pricing:
                pricing_service = PricingService(self.aws_client)
                for instance_type in instance_types:
                    try:
                        pricing_data = pricing_service.get_pricing(
                            instance_type.instance_type,
                            self.aws_client.region
                        )
                        instance_type.pricing = PricingInfo(
                            on_demand_price=pricing_data.get('on_demand'),
                            spot_price=pricing_data.get('spot')
                        )
                    except Exception:
                        # If pricing fails, continue without pricing info
                        pass

            return instance_types

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "Unknown")
            error_msg = e.response.get("Error", {}).get("Message", str(e))

            # Check for region-specific errors
            if error_code in ("AuthFailure", "UnauthorizedOperation"):
                logger.error(f"Authorization error in region {self.aws_client.region}: {error_code}")
                raise AWSRegionError(
                    f"Not authorized to access EC2 in region '{self.aws_client.region}'.\n"
                    f"This region may not be enabled for your account or you may lack permissions.\n"
                    f"Use 'instancepedia regions' to see available regions."
                ) from e
            elif error_code in ("InvalidRegionName", "InvalidParameterValue"):
                logger.error(f"Invalid region '{self.aws_client.region}': {error_code}")
                raise AWSRegionError(
                    f"Region '{self.aws_client.region}' is not valid.\n"
                    f"Use 'instancepedia regions' to see available regions."
                ) from e

            # Generic error
            logger.error(f"AWS API error in region {self.aws_client.region}: {error_code}")
            raise InstanceTypeError(f"AWS API error ({error_code}): {error_msg}") from e
        except BotoCoreError as e:
            logger.error(f"AWS connection error in region {self.aws_client.region}: {e}")
            raise InstanceTypeError(f"AWS connection error: {str(e)}") from e
        except (AWSRegionError, InstanceTypeError):
            # Re-raise our custom exceptions as-is
            raise
        except Exception as e:
            logger.error(f"Failed to fetch instance types in region {self.aws_client.region}: {e}")
            raise InstanceTypeError(f"Failed to fetch instance types: {str(e)}") from e
    
    def update_instance_pricing(self, instance_type: InstanceType) -> None:
        """
        Update pricing information for a single instance type
        
        Args:
            instance_type: InstanceType to update pricing for
        """
        try:
            pricing_service = PricingService(self.aws_client)
            pricing_data = pricing_service.get_pricing(
                instance_type.instance_type,
                self.aws_client.region
            )
            instance_type.pricing = PricingInfo(
                on_demand_price=pricing_data.get('on_demand'),
                spot_price=pricing_data.get('spot')
            )
        except Exception:
            # If pricing fails, set to None
            instance_type.pricing = None

